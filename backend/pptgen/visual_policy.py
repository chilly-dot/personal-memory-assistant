"""Paper-first matching and conservative recovery of concept quantity limits."""
import re


def auto_budget(selected):
    parents = {im.get('parent_figure') for im in selected if im.get('parent_figure')}
    identities = set()
    for im in selected:
        if im['file'] in parents: continue
        number = im.get('figure_number') or im.get('vision_figure_number')
        source = im.get('source_document') or im.get('source')
        identities.add((source,number) if source and number else im['file'])
    count = len(identities)
    # Four distinct originals count as ample supply, independent of deck length.
    return 3 if count >= 4 else 10


def improve_visuals(outline, selected, mode, budget):
    """Convert existing method pages; never replace figures, data, or results."""
    o = outline.model_copy(deep=True)
    notes = []; paper_added = diagrams_added = 0
    method = re.compile(r'方法|原理|框架|流程|模型|结构|特征|融合|训练|推理|检索|编码|网络|检测|识别|method|architecture|pipeline', re.I)
    result = re.compile(r'结果|实验|性能|比较|对比|消融|评估|数据集|指标|准确|result|experiment|benchmark|dataset', re.I)
    if mode == 'auto':
        excess = [s for s in o.slides if s.layout == 'illustration' and not s.figure][budget:]
        for s in excess:
            if method.search(s.title) and not result.search(s.title) and re.search(r'关系|步骤|模块|提取|融合|输入|输出|流程|feature|module|pipeline',s.core,re.I):
                s.layout='diagram';s.art_prompt='';diagrams_added+=1
    candidates = [s for s in o.slides if not s.figure and s.layout in {'bullets','twoCol','cards3'}
                  and s.core.strip() and method.search(s.title) and not result.search(s.title)]
    parents = {im.get('parent_figure') for im in selected if im.get('parent_figure')}
    for s in candidates:
        # Only an explicit shared technical term is sufficient for local matching.
        terms = re.findall(r'[A-Za-z][A-Za-z0-9-]{2,}|[\u4e00-\u9fff]{2,}', s.title)
        match = next((im for im in selected if im['file'] not in parents and any(
            t.lower() in ' '.join(str(im.get(k,'')) for k in ('caption','vision_description','vision_text','display_name')).lower()
            for t in terms if t.lower() not in {'方法','模型','结构','原理','method','model'})), None)
        if match:
            s.figure = match['file']; s.layout = 'figureLeft'; s.art_prompt = ''; paper_added += 1
    if paper_added: notes.append(f'已优先匹配{paper_added}页已选中的论文图。')
    if diagrams_added: notes.append(f'已安排{diagrams_added}页依据原文的可编辑结构图，生成时核对关系与证据。')
    return o, notes
