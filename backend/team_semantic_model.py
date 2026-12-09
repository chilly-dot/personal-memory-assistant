"""Offline preparation of a pinned model with FP32 matrix activations.

The three fixed embedding tables retain their original quantization. Linear
weights are dequantized once; dynamic activation quantization is removed from
both projections and attention. No training, downloads or runtime conversion.
"""
import hashlib
from pathlib import Path


def _float_graph(model,expected_matmuls=96):
    import numpy as np
    from onnx import helper,numpy_helper
    producer={s:n for n in model.graph.node for s in n.output}
    initial={n.name:n for n in model.graph.initializer};consumers={}
    for node in model.graph.node:
        for name in node.input:consumers.setdefault(name,[]).append(node)
    replacements={};weights=[]
    def operand(name,zero):
        if name in initial:
            scale=name.removesuffix('_quantized')+'_scale'
            values=(numpy_helper.to_array(initial[name]).astype(np.float32)-
                    numpy_helper.to_array(initial[zero]).astype(np.float32))*numpy_helper.to_array(initial[scale])
            output=name+'_portable_float';weights.append(numpy_helper.from_array(values,output));return output
        quant=producer[name]
        if quant.op_type!='DynamicQuantizeLinear' or quant.output[2]!=zero:raise ValueError('Unexpected activation quantization')
        return quant.input[0]
    for node in model.graph.node:
        if node.op_type!='MatMulInteger':continue
        a,b,az,bz=node.input;casts=consumers[node.output[0]]
        if len(casts)!=1 or casts[0].op_type!='Cast':raise ValueError('Unexpected integer output')
        products=consumers[casts[0].output[0]]
        if len(products)!=1 or products[0].op_type!='Mul':raise ValueError('Unexpected output scale')
        dest=products[0]
        replacements[dest.name]=helper.make_node('MatMul',[operand(a,az),operand(b,bz)],list(dest.output),name=dest.name+'_portable')
    if len(replacements)!=expected_matmuls:raise ValueError('Unexpected model matrix count')
    nodes=[replacements.get(n.name,n) for n in model.graph.node]
    needed={o.name for o in model.graph.output};kept=[]
    for node in reversed(nodes):
        if any(name in needed for name in node.output):kept.append(node);needed.update(node.input)
    arrays=[n for n in model.graph.initializer if n.name in needed]+[n for n in weights if n.name in needed]
    del model.graph.node[:];model.graph.node.extend(reversed(kept))
    del model.graph.initializer[:];model.graph.initializer.extend(arrays)
    return model


def prepare_portable(source,target):
    """Only convert the verified public source, and verify the derived bytes."""
    from .team_semantic import FILES,INFERENCE_FILE
    source=Path(source);target=Path(target)
    with source.open('rb') as stream:actual=hashlib.file_digest(stream,'sha256').hexdigest()
    if actual!=FILES['model.onnx'][1]:raise ValueError('Unverified model source')
    import onnx
    model=_float_graph(onnx.load(source));onnx.checker.check_model(model)
    data=model.SerializeToString(deterministic=True)
    if hashlib.sha256(data).hexdigest()!=FILES[INFERENCE_FILE][1]:raise ValueError('Derived model checksum mismatch')
    temporary=target.with_suffix('.part');temporary.write_bytes(data);temporary.replace(target)
