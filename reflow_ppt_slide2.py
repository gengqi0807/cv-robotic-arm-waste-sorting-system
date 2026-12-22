from copy import deepcopy

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.dml import MSO_LINE
from pptx.util import Inches, Pt


SOURCE = "基于计算机视觉的智能机械臂垃圾分拣与管理系统(3).pptx"
OUTPUT = "基于计算机视觉的智能机械臂垃圾分拣与管理系统(3)-第二页拦腰布局.pptx"


def remove_shape(shape):
    shape._element.getparent().remove(shape._element)


def move(shape, left, top, width=None, height=None):
    shape.left = Inches(left)
    shape.top = Inches(top)
    if width is not None:
        shape.width = Inches(width)
    if height is not None:
        shape.height = Inches(height)


def insert_shape(slide, shape, index):
    element = shape._element
    element.getparent().remove(element)
    slide.shapes._spTree.insert(index, element)


def add_background(slide, left, top, width, height, color):
    shape = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE,
        Inches(left), Inches(top), Inches(width), Inches(height),
    )
    shape.fill.solid()
    shape.fill.fore_color.rgb = RGBColor(*color)
    shape.line.fill.background()
    insert_shape(slide, shape, 2)
    return shape


def add_card(slide, left, top, width, height):
    shape = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE,
        Inches(left), Inches(top), Inches(width), Inches(height),
    )
    shape.fill.solid()
    shape.fill.fore_color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    shape.line.color.rgb = RGBColor(0xD9, 0xE3, 0xEF)
    shape.line.width = Pt(0.8)
    insert_shape(slide, shape, 3)
    return shape


presentation = Presentation(SOURCE)
slide = presentation.slides[1]

# Remove the five-step system-flow row only. All other slide content remains intact.
for shape in list(slide.shapes):
    if Inches(2.80) <= shape.top < Inches(4.20):
        remove_shape(shape)

# The existing 01 decorative fragments are tied to the old three-row layout.
for shape in list(slide.shapes):
    if not getattr(shape, "has_text_frame", False) and Inches(1.45) <= shape.top < Inches(2.05):
        remove_shape(shape)

# Remove the previous progress panels and icon decorations; their text is reused below.
for shape in list(slide.shapes):
    if not getattr(shape, "has_text_frame", False) and Inches(4.50) <= shape.top < Inches(6.20):
        remove_shape(shape)

# A horizontal band creates the "waist" composition from the reference image.
add_background(slide, 0, 1.58, 13.333, 3.20, (0x18, 0x82, 0xE8))
add_card(slide, 0.95, 2.08, 11.43, 1.92)
add_card(slide, 0.95, 4.82, 5.42, 1.50)
add_card(slide, 6.96, 4.82, 5.42, 1.50)

# Reuse the original text boxes and font sizes; only their positions change.
by_text = {shape.text.strip(): shape for shape in slide.shapes if getattr(shape, "has_text_frame", False)}

move(by_text["01"], 1.32, 2.34)
move(by_text["项目目标"], 1.78, 2.28, 1.60, 0.31)
move(by_text["以计算机视觉为核心，识别垃圾类别与位置，将图像坐标换算为机械臂抓取坐标，完成分类投放，并通过网页记录与查看分拣结果。"], 1.32, 2.82, 10.30, 0.72)

move(by_text["03"], 1.03, 4.32)
move(by_text["当前进展"], 1.48, 4.27, 1.60, 0.31)
move(by_text["已跑通"], 1.35, 5.03, 3.70, 0.22)
move(by_text["固定位置物体的摄像头识别与分类分拣"], 1.35, 5.33, 4.55, 0.34)
move(by_text["正在推进"], 7.34, 5.00, 4.35, 0.22)
move(by_text["多位置抓取"], 7.34, 5.29, 2.20, 0.32)
move(by_text["稳定性验证"], 7.34, 5.59, 2.20, 0.32)
move(by_text["分拣数据闭环"], 7.34, 5.89, 2.40, 0.32)

# Keep the footer and slide number in their original positions.
presentation.save(OUTPUT)
print(f"Saved {OUTPUT}")
