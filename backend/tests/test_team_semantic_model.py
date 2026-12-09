"""Portable graph conversion preserves dequantized weights and float operands."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from backend.team_semantic_model import _float_graph,prepare_portable


class SourceIntegrityTests(unittest.TestCase):
    def test_unverified_source_cannot_create_or_replace_model(self):
        with tempfile.TemporaryDirectory() as home:
            source=Path(home)/'bad.onnx';source.write_bytes(b'not a verified public model')
            target=Path(home)/'portable.onnx';target.write_bytes(b'existing model')
            with self.assertRaisesRegex(ValueError,'Unverified'):prepare_portable(source,target)
            self.assertEqual(target.read_bytes(),b'existing model')


@unittest.skipUnless(importlib.util.find_spec('onnx') and importlib.util.find_spec('onnxruntime'),'Optional preparation/runtime packages required')
class GraphNumericsTests(unittest.TestCase):
    def run_graph(self,dynamic_b):
        import numpy as np
        import onnx
        from onnx import helper as h,numpy_helper as n,TensorProto as T
        import onnxruntime as ort
        nodes=[h.make_node('DynamicQuantizeLinear',['X'],['aq','as','az'],name='a_quant')]
        initial=[];inputs=[h.make_tensor_value_info('X',T.FLOAT,[1,2])]
        if dynamic_b:
            nodes.append(h.make_node('DynamicQuantizeLinear',['B'],['bq','bs','bz'],name='b_quant'))
            inputs.append(h.make_tensor_value_info('B',T.FLOAT,[2,2]));b,bz,bs='bq','bz','bs'
        else:
            initial=[n.from_array(np.array([[1,-3],[5,7]],dtype=np.int8),'weight_quantized'),
                     n.from_array(np.array([1,-1],dtype=np.int8),'weight_zero_point'),
                     n.from_array(np.array([.25,.5],dtype=np.float32),'weight_scale')]
            b,bz,bs='weight_quantized','weight_zero_point','weight_scale'
        nodes.extend([h.make_node('MatMulInteger',['aq',b,'az',bz],['integer'],name='integer_mm'),
                      h.make_node('Cast',['integer'],['cast'],to=T.FLOAT,name='cast_mm'),
                      h.make_node('Mul',['as',bs],['scale'],name='scale_mm'),
                      h.make_node('Mul',['cast','scale'],['Y'],name='output_mm')])
        model=h.make_model(h.make_graph(nodes,'synthetic',inputs,[h.make_tensor_value_info('Y',T.FLOAT,[1,2])],initial),
                           opset_imports=[h.make_opsetid('',13)],ir_version=10)
        converted=_float_graph(model,expected_matmuls=1);onnx.checker.check_model(converted)
        self.assertEqual([node.op_type for node in converted.graph.node],['MatMul'])
        session=ort.InferenceSession(converted.SerializeToString(),providers=['CPUExecutionProvider'])
        feed={'X':np.array([[2,3]],dtype=np.float32)}
        if dynamic_b:feed['B']=np.array([[.5,1.5],[2,-1]],dtype=np.float32)
        return session.run(None,feed)[0]

    def test_static_per_column_weights_are_dequantized_correctly(self):
        import numpy as np
        np.testing.assert_array_equal(self.run_graph(False),[[3,10]])

    def test_attention_operands_bypass_dynamic_quantization(self):
        import numpy as np
        np.testing.assert_array_equal(self.run_graph(True),[[7,0]])


if __name__=='__main__':unittest.main()
