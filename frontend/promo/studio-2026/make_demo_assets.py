"""Create a synthetic paper and real PPT renderer output for the product film."""
import json, shutil, subprocess, sys, argparse
from pathlib import Path
import fitz
from PIL import Image, ImageDraw, ImageFont

studio=Path(__file__).resolve().parent
root=studio.parents[2]
build=root/'build/promo-studio';build.mkdir(parents=True,exist_ok=True)
assets=studio/'assets';assets.mkdir(exist_ok=True)
im=Image.new('RGB',(1200,500),'#F7F9FC');d=ImageDraw.Draw(im)
font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',32);small=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',23)
for i,label in enumerate(['输入问题','检索资料','组织依据','生成回答']):
 x=40+i*290;d.rounded_rectangle((x,170,x+245,310),radius=16,fill='#E6EDF5',outline='#1F4E79',width=3);d.text((x+48,210),label,font=font,fill='#1F4E79')
 if i<3:d.line((x+245,240,x+280,240),fill='#F99A28',width=5);d.polygon([(x+280,240),(x+270,233),(x+270,247)],fill='#F99A28')
d.text((40,50),'示例图 1 · 检索增强生成流程',font=font,fill='#1F4E79');d.text((40,380),'合成研究资料，用于展示素材导入；无实验性能数据。',font=small,fill='#64748B')
im.save(assets/'figure.png')
doc=fitz.open();page=doc.new_page(width=842,height=595);page.insert_text((50,60),'Retrieval-Augmented Generation: Synthetic Research Notes',fontsize=19)
body=('This synthetic document illustrates a retrieval workflow for a personal knowledge workspace. The system imports source documents, retrieves related passages, organizes evidence and generates editable reports. Original source figures and conceptual diagrams can be used together. No empirical benchmark is claimed in this demonstration.\n')*5
page.insert_textbox(fitz.Rect(50,90,790,265),body,fontsize=10);page.insert_image(fitz.Rect(60,290,782,580),filename=str(assets/'figure.png'));doc.save(root/'build/promo-demo-paper.pdf')
subprocess.run(['node',str(root/'backend/pptgen/assets/deck_renderer.js'),str(studio/'demo-deck.json'),str(build/'demo.pptx'),str(assets)],check=True)
sys.path.insert(0,str(root))
from backend.pptqa.render_preview import render
parser=argparse.ArgumentParser();parser.add_argument('--soffice');args=parser.parse_args()
soffice=args.soffice or shutil.which('soffice') or 'C:/Program Files/LibreOffice/program/soffice.exe'
subprocess.run([soffice,'-env:UserInstallation='+ (build/'lo-profile').as_uri(),'--headless','--convert-to','pdf','--outdir',str(build),str(build/'demo.pptx')],check=True,timeout=120)
pdf=fitz.open(build/'demo.pdf')
for i,page in enumerate(pdf):page.get_pixmap(matrix=fitz.Matrix(1.5,1.5),alpha=False).save(assets/f'slide-{i+1}.png')
print(json.dumps({'paper':'synthetic','slides':len(pdf),'renderer':'current project editorial renderer'}))
