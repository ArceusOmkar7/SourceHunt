from pathlib import Path
from reportlab.pdfgen import canvas
from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A2
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph
from reportlab.lib.styles import ParagraphStyle

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output/pdf/supplier-search-A2-poster.pdf'
OUT.parent.mkdir(parents=True,exist_ok=True)
for n,f in [('UI','segoeui.ttf'),('UIB','segoeuib.ttf')]:pdfmetrics.registerFont(TTFont(n,'C:/Windows/Fonts/'+f))
pdfmetrics.registerFontFamily('UI',normal='UI',bold='UIB')
W,H=A2; M=34; GAP=24; CW=W-2*M; COL=(CW-2*GAP)/3; LX=M; MX=M+COL+GAP; RX=M+2*(COL+GAP); HERO=2*COL+GAP
C=canvas.Canvas(str(OUT),pagesize=A2,pageCompression=1)
C.setTitle('Supplier Search | A2 Project Presentation')
C.setAuthor('Abhyuday Rakam and Omkar Mahindrakar')
C.setSubject('Agentic supplier discovery with Ollama, architecture, methodology and evidence')
RED=HexColor('#B63D2E');INK=HexColor('#222A31');MUTED=HexColor('#536273');BLUE=HexColor('#0755DF');PALE=HexColor('#F0F4FA');LINE=HexColor('#CCD6E2');DARK=HexColor('#101A25');GREEN=HexColor('#36C98F');CYAN=HexColor('#56CFE8')

def box(x,y,w,h,color,r=0,stroke=None):
 C.setFillColor(color);C.setStrokeColor(stroke or color)
 if r:C.roundRect(x,H-y-h,w,h,r,fill=1,stroke=bool(stroke))
 else:C.rect(x,H-y-h,w,h,fill=1,stroke=bool(stroke))
def txt(x,y,s,size=16,color=INK,font='UI'):
 C.setFont(font,size);C.setFillColor(color);C.drawString(x,H-y-size*.8,s)
def centered(x,y,w,s,size,color=INK,font='UI'):
 C.setFont(font,size);C.setFillColor(color);C.drawCentredString(x+w/2,H-y-size*.8,s)
def p(x,y,w,s,size=16,color=INK,leading=None):
 style=ParagraphStyle('p',fontName='UI',fontSize=size,leading=leading or size*1.33,textColor=color)
 q=Paragraph(s,style);_,h=q.wrap(w,1000);q.drawOn(C,x,H-y-h);return h
def head(x,y,s,w=COL,size=20):return p(x,y,w,'<b>'+s+'</b>',size,RED,leading=size*1.15)
def arrow(x1,y1,x2,y2):
 import math
 C.setStrokeColor(HexColor('#6D7E91'));C.setLineWidth(1.4);C.line(x1,H-y1,x2,H-y2)
 a=math.atan2(y2-y1,x2-x1)
 for d in [-.5,.5]:C.line(x2,H-y2,x2-6*math.cos(a+d),H-y2+6*math.sin(a+d))
def node(x,y,w,h,title,body,dark=False):
 box(x,y,w,h,DARK if dark else white,6,LINE if not dark else None)
 txt(x+11,y+11,title,14.5,white if dark else INK,'UIB')
 p(x+11,y+31,w-22,body,11.5,HexColor('#C9DBEE') if dark else MUTED,leading=14)

# Match the supplied academic reference: institutional header and red project band.
logo=ROOT/'tmp/pdfs/university-logo.png'
C.drawImage(str(logo),M,H-20-80,width=65,height=80,mask='auto')
centered(M+88,17,CW-88,'Computer Science and Engineering Projects',30,INK,'UI')
centered(M+88,58,CW-88,'Navrachna University  |  Fourth Year B.Tech CSE',20,INK)
box(M-11,116,CW+22,132,RED)
centered(M,128,CW,'Supplier Search: Agentic Supplier Discovery',34,white,'UIB')
centered(M,174,CW,'An Ollama-powered platform for evidence-led industrial sourcing',19,white)
centered(M,205,CW,'Abhyuday Rakam (23000250)  |  Omkar Mahindrakar (23000233)',15,white)
centered(M,229,CW,'Mentored by: Dr. Ashish Jani  |  Project area: Agentic AI',14,white)

# Main screenshot spans two columns, as in the reference.
im=ImageReader(str(ROOT/'.impeccable/review/supplier-cards-desktop.png'));iw,ih=im.getSize(); sh=HERO*ih/iw
C.drawImage(im,M,H-271-sh,width=HERO,height=sh,mask='auto')
p(M,271+sh+8,HERO,'<b>Fig. 1:</b> Saved steel-rods search in Vadodara: ranked supplier cards, certificate claims, map and contact actions.',12,MUTED,leading=16)

# Right: agent architecture with the exact tool names exposed by the code.
head(RX,269,'Agent Architecture and Tool Connections',size=20)
box(RX,322,COL,835,PALE,0,LINE)
ax=RX+11; aw=COL-22; cx=ax+aw/2
node(ax,337,aw,52,'Web interface + FastAPI','Required product + city; requests and results')
arrow(cx,389,cx,407)
node(ax,407,aw,61,'LangGraph orchestrator','Shared run state; discovery and certification<br/>stages; ranking and recommendation')
arrow(cx,468,cx,486)
node(ax,486,aw,64,'Ollama: shared local LLM','Interprets requests and structures facts;<br/>supports both tool-using agents',True)
arrow(cx,550,cx,579)

def agent_panel(y,h,title,tools,tint):
    box(ax,y,aw,h,white,6,LINE)
    box(ax+1,y+1,aw-2,34,tint,5)
    txt(ax+11,y+9,title,15,INK,'UIB')
    txt(ax+11,y+43,'Reason > call tool > inspect observation',10.5,MUTED)
    for i,(name,desc) in enumerate(tools):
        yy=y+66+i*23
        box(ax+11,yy+3,4,4,BLUE,2)
        txt(ax+23,yy,name,11.3,INK,'UIB')
        C.setFont('UI',10.2);C.setFillColor(MUTED)
        C.drawRightString(ax+aw-11,H-yy-8,desc)

agent_panel(579,135,'1. Discovery agent',[
 ('search_suppliers','Exa search'),
 ('analyze_supplier_site','Read + extract'),
 ('list_found_suppliers','Track candidates')],HexColor('#E5EEFF'))
arrow(cx,714,cx,742)
agent_panel(742,205,'2. Certification agent',[
 ('list_claims','Load certificates'),
 ('check_issuer_nabcb','Issuer accreditation'),
 ('check_certipedia_tuv','TUV directory'),
 ('verify_iaf','IAF API route'),
 ('check_lab_nabl','NABL lab check'),
 ('record_manual_followup','BIS / other claims')],HexColor('#E8F3EC'))
arrow(cx,947,cx,966)
node(ax,966,aw,64,'Fixed-rule ranking + SQLite','Score location, capability and evidence;<br/>persist facts, sources, checks and history')
arrow(cx,1030,cx,1048)
node(ax,1048,aw,51,'Supplier cards + map + contact','Results return through FastAPI to the buyer',True)
p(ax,1112,aw,'Agents gather and structure evidence through their tools. Fixed scoring rules turn the stored facts into a ranked supplier shortlist.',10.5,MUTED,leading=14)

# Narrative and methodology use the two left columns.
y0=748
head(LX,y0,'Problem Statement')
p(LX,y0+31,COL,'Industrial supplier information is scattered across different websites. Buyers must separately assess products, locations, certification claims and contact details.',16,leading=22)
head(LX,899,'Motivation')
p(LX,930,COL,'Bring discovery and evidence into one place, so a buyer can compare suppliers and understand what is confirmed before making contact.',16,leading=22)
head(LX,1035,'Description')
p(LX,1066,COL,'A web application that uses Ollama and tool-using agents to extract supplier facts, check available registries, rank local candidates and display their locations.',16,leading=22)
head(MX,y0,'Methodology')
steps=[('1','Understand the request','Parse product, location and alternative terms.'),('2','Discover suppliers','Find relevant suppliers and read company websites.'),('3','Extract grounded facts','Ollama structures capabilities and certificate claims.'),('4','Check certification evidence','Use available registries; retain status and sources.'),('5','Filter and rank','Exclude unrelated locations; calculate fixed scores.'),('6','Inspect and connect','Select a card, inspect its map, then email or call.')]
for i,(num,title,body) in enumerate(steps):
 yy=786+i*61
 if i<5:
  C.setStrokeColor(LINE);C.setLineWidth(1.2);C.line(MX+14,H-yy-28,MX+14,H-yy-61)
 box(MX,yy,29,29,DARK,14)
 centered(MX,yy+6,29,num,16,CYAN,'UIB')
 txt(MX+41,yy,title,15,RED,'UIB')
 p(MX+41,yy+23,COL-41,body,13,MUTED,leading=17)

# Lower figures use the reference's dark analytical panels without invented data.
Y=1206; PH=170
box(LX,Y,COL,PH,DARK)
txt(LX+17,Y+15,'TRANSPARENT MATCH SCORE',13,CYAN,'UIB')
for i,(name,score,color) in enumerate([('Location',20,CYAN),('Capability match',40,HexColor('#5F94FF')),('Certificate evidence',40,GREEN)]):
 yy=Y+49+i*36
 txt(LX+17,yy,name,12,white)
 C.setFont('UIB',12);C.setFillColor(color);C.drawRightString(LX+COL-17,H-yy-10,str(score))
 box(LX+17,yy+21,COL-34,5,HexColor('#283748'));box(LX+17,yy+21,(COL-34)*score/40,5,color)
p(LX,Y+PH+7,COL,'<b>Fig. 2:</b> Maximum ranking weights, totaling 100 points.',11.5,MUTED,leading=15)
box(MX,Y,COL,PH,DARK)
txt(MX+17,Y+15,'SAVED DEMONSTRATION',13,CYAN,'UIB')
txt(MX+18,Y+47,'6',39,white,'UIB');txt(MX+68,Y+61,'suppliers shortlisted',14,white)
txt(MX+18,Y+100,'1',29,HexColor('#FEB86A'),'UIB');txt(MX+68,Y+109,'unrelated location excluded',12.5,white)
p(MX+18,Y+145,COL-36,'Query: steel rods in Vadodara',11,HexColor('#BED0E1'),leading=14)
p(MX,Y+PH+7,COL,'<b>Fig. 3:</b> One saved search; not an accuracy benchmark.',11.5,MUTED,leading=15)

Y2=1430; PH2=161
box(LX,Y2,COL,PH2,DARK)
txt(LX+17,Y2+15,'CERTIFICATE EVIDENCE STATES',12.5,CYAN,'UIB')
for i,(name,desc,color) in enumerate([('Verified','Confirmed by an applicable registry.',GREEN),('Claimed','Mentioned by a supplier or listing.',HexColor('#FEB86A')),('Not verified','Missing or incomplete confirmation.',HexColor('#BBC8D7'))]):
 yy=Y2+47+i*35;txt(LX+17,yy,name,13,color,'UIB');txt(LX+17,yy+18,desc,10.5,white)
p(LX,Y2+PH2+7,COL,'<b>Fig. 4:</b> Labels distinguish assertions from evidence.',11.5,MUTED,leading=15)
box(MX,Y2,COL,PH2,DARK)
txt(MX+17,Y2+15,'EVIDENCE AND INTERACTION',12.5,CYAN,'UIB')
p(MX+17,Y2+45,COL-34,'<b>Certificate checks</b><br/>IAF, NABL and issuer directories<br/><br/><b>Buyer actions</b><br/>Supplier map, certificate profile, email and call',13,white,leading=18)
p(MX,Y2+PH2+7,COL,'<b>Fig. 5:</b> Evidence inspection and direct seller contact.',11.5,MUTED,leading=15)

# Right column: impact and honest scope, instead of an invented deployment URL.
head(RX,1188,'Socio-Economic Perspective and Conclusion',size=20)
bullets=['Brings fragmented supplier discovery and certificate evidence into one research workspace.','Helps buyers compare local suppliers before approaching a seller.','Keeps certificate status and source links visible for an informed sourcing decision.','Uses Ollama for local language-model inference and fixed rules for transparent scoring.']
yy=1254
for s in bullets:
 txt(RX,yy,'>',15,RED,'UIB');h=p(RX+16,yy,COL-16,s,14.5,leading=20);yy+=h+13
box(RX,1481,COL,110,PALE,4,LINE)
txt(RX+14,1494,'Core technology',16,RED,'UIB')
p(RX+14,1521,COL-28,'Ollama local LLM<br/>LangGraph agent orchestration<br/>FastAPI backend and SQLite storage',13,MUTED,leading=18)
C.setStrokeColor(LINE);C.line(M,H-1643,W-M,H-1643)
p(M,1652,CW,'Sources: project implementation and saved Vadodara demonstration. Ollama local LLM | FastAPI | LangGraph | SQLite.  A2 portrait: 420 x 594 mm.',10,MUTED,leading=14)
C.showPage();C.save();print(OUT)
