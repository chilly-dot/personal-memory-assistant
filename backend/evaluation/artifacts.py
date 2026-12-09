"""Real browser PDF export and editable PPT rendering, with synthetic documents."""
import argparse
import io
import json
import os
import tempfile
import time
import zipfile
from xml.etree import ElementTree as ET
from pathlib import Path


def run(args):
    out=Path(args.output).resolve();out.mkdir(parents=True,exist_ok=True)
    report={'checks':[],'scope':'Synthetic fixtures; actual Edge, Node/PptxGenJS, LibreOffice and Poppler; no AI quality score'}
    def check(name,passed,**detail):
        report['checks'].append({'name':name,'passed':bool(passed),**detail})
        (out/'results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    with tempfile.TemporaryDirectory(prefix='pm-artifact-eval-') as temp:
        os.environ['PM_DATA_DIR']=temp;os.environ['PM_SKILLS_DIR']=str(Path(temp)/'skills')
        import fitz
        from backend import resumegen
        from backend.api.resume import _docx_build
        from backend.api.importer import _extract_text_bytes
        from backend.pptgen.spec import DeckSpec
        from backend.pptgen.pipeline import _run_node_renderer
        from backend.pptqa.render_preview import render
        from backend.pptqa.qa_pptx import inspect_pptx
        state={'personalInfo':{'name':'Synthetic Student','applicationPosition':'Backend Engineer',
            'email':'synthetic@example.invalid','phone':'13800000000'},'career':{'pageMode':'single','direction':'ai-app'},
            'projects':[{'id':1,'projectName':'FastAPI Memory','role':'负责后端检索与测试',
                'briefIntroduction':'个人资料检索应用',
                'description':'主要工作：开发FastAPI检索服务和回归测试\n技术难题：设计本地向量检索与账号隔离\n成果亮点：完成12项API测试\n技术栈：Python FastAPI NumPy'}],
            'summary':'负责后端开发与测试，关注资料可追溯性。'}
        for variant in ('standard','project','compact','reference'):
            data={**state,'resumeSetting':{'currentTemplate':'pro-'+variant}}
            start=time.perf_counter()
            try:
                payload=resumegen.export_pdf(data,variant);path=out/f'resume-{variant}.pdf';path.write_bytes(payload)
                doc=fitz.open(stream=payload,filetype='pdf');text=''.join(page.get_text() for page in doc)
                check('resume_pdf_'+variant,len(doc)==1 and 'FastAPI Memory' in text and 'Synthetic Student' in text,
                    pages=len(doc),duration_ms=(time.perf_counter()-start)*1000,bytes=len(payload))
                if variant=='reference':doc[0].get_pixmap(matrix=fitz.Matrix(1,1)).save(str(out/'resume-reference.png'))
                doc.close()
            except Exception as exc:check('resume_pdf_'+variant,False,error=str(exc))
            buffer=io.BytesIO();_docx_build(data,{'professional':variant}).save(buffer)
            (out/f'resume-{variant}.docx').write_bytes(buffer.getvalue())
            text=_extract_text_bytes('resume.docx',buffer.getvalue())
            check('resume_docx_'+variant,'FastAPI Memory' in text and 'Synthetic Student' in text,bytes=len(buffer.getvalue()))
        slides=[{'layout':'cover','title':'合成系统量化评测'},
            {'layout':'agenda','title':'验证范围','bullets':['检索与证据','数据与导出','运行与恢复']},
            {'layout':'bullets','title':'检索与证据验证','bullets':['所有数字均为合成测试数据','检索结果须标记真实来源']},
            {'layout':'twoCol','title':'前后对照','cols':[{'head':'基线','body':'记录改进前的行为'},{'head':'改进后','body':'使用同样输入复测'}]},
            {'layout':'cards3','title':'三个维度','cards':[{'head':k,'body':'本页为合成资料'} for k in ('正确性','性能','可用性')]},
            {'layout':'flow','title':'评测执行流程','steps':[{'head':k,'body':'可重复执行'} for k in ('固定样本','运行程序','核对产物')]},
            {'layout':'table','title':'固定测试数据','table':{'headers':['样本','数量'],'rows':[['A','10'],['B','20']]}},
            {'layout':'chart','title':'合成对比图','chart':{'type':'bar','categories':['A','B'],'series':[{'name':'示例','values':[10,20]}]}},
            {'layout':'quote','title':'证据引用','quote_text':'结论需要由真实执行结果支持。','quote_source':'合成测试说明'},
            {'layout':'conclusion','title':'下一步验证','conclusions':['继续扩大真实任务样本','复测故障恢复和长时间运行']},
            {'layout':'closing','title':'测试结束'}]
        for theme in ('ivory','deep-blue','dark-tech'):
            directory=out/theme;directory.mkdir(exist_ok=True);(directory/'assets').mkdir(exist_ok=True)
            spec=DeckSpec(scenario='general',qa_profile='classroom',theme=theme,title='合成系统量化评测',author='Synthetic evaluation',
                sections=['检索与证据','数据与导出','运行与恢复'],slides=slides)
            start=time.perf_counter()
            try:
                path=_run_node_renderer(spec,directory)
                with zipfile.ZipFile(path) as archive:
                    names=[n for n in archive.namelist() if n.startswith('ppt/slides/slide') and n.endswith('.xml')]
                    trees=[ET.fromstring(archive.read(n)) for n in names]
                    texts=[n.text or '' for tree in trees for n in tree.iter('{http://schemas.openxmlformats.org/drawingml/2006/main}t')]
                    text_shapes=sum(len(list(tree.iter('{http://schemas.openxmlformats.org/presentationml/2006/main}txBody'))) for tree in trees)
                check('ppt_editable_'+theme,len(names)==len(slides) and '检索与证据验证' in texts,slides=len(names),text_shapes=text_shapes)
                qa=inspect_pptx(path,profile='classroom');(directory/'qa.json').write_text(json.dumps(qa,ensure_ascii=False,indent=2),encoding='utf-8')
                report.setdefault('ppt_static_qa',{})[theme]=qa
                render(path,directory/'preview',dpi=72,montage=directory/'montage.png',soffice=args.soffice,pdftoppm=args.pdftoppm)
                pdf=fitz.open(directory/'preview/deck.pdf')
                extracted=' '.join(page.get_text() for page in pdf)
                anchors=['合成系统量化评测','运行与恢复','检索与证据验证','前后对照','评测执行流程','固定测试数据','合成对比图','测试结束']
                check('ppt_render_'+theme,len(pdf)==len(slides) and all(x in extracted for x in anchors),pages=len(pdf),
                    anchor_hits=sum(x in extracted for x in anchors),anchor_total=len(anchors),duration_ms=(time.perf_counter()-start)*1000)
                pdf.close()
            except Exception as exc:check('ppt_render_'+theme,False,error=str(exc))
    report['passed']=sum(x['passed'] for x in report['checks']);report['total']=len(report['checks'])
    (out/'results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'passed':report['passed'],'total':report['total']}))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',required=True)
    p.add_argument('--soffice',required=True);p.add_argument('--pdftoppm',required=True);run(p.parse_args())
