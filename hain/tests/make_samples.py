"""Create a demo manuscript + reference PDFs in samples/ (also used by the tests)."""
import os
import sys

import docx
import dahon as pymupdf

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "samples")

REFS = {
    "Smith_Jones_2020_urban_heat.pdf": {
        "title": "Urban Heat Islands and Public Health in Southeast Asian Cities",
        "authors": "Alan Smith and Maria Jones", "year": 2020, "first_page": 201,
        "pages": [
            "Abstract. Cities across Southeast Asia are warming faster than the surrounding countryside. "
            "This article reviews evidence on how urban heat islands affect the health of residents. "
            "Introduction. Dense construction, dark roofing materials and the loss of tree cover trap heat during the day "
            "and release it slowly at night.",
            "Night-time temperatures matter most for health because the body cannot recover from daytime heat stress. "
            "Heat-related hospital admissions rose by eleven percent for every degree of night-time warming in our sample. "
            "Elderly residents living alone on upper floors of older apartment blocks faced the highest risk.",
            "Green roofs and street trees lowered surface temperatures by up to four degrees in the districts we studied. "
            "However, the benefits were unevenly distributed, and wealthier neighbourhoods received most of the new planting. "
            "We argue that cooling policy must be treated as a question of environmental justice rather than engineering alone.",
            "Conclusion. Municipal governments should prioritise shade and ventilation in low-income districts. "
            "Early warning systems combined with community check-ins can reduce deaths during extreme heat events.",
        ],
    },
    "Lee_2019_remote_work.pdf": {
        "title": "Remote Work, Productivity and the Boundaries of the Home Office",
        "authors": "Jin Lee", "year": 2019, "first_page": 45,
        "pages": [
            "Introduction. Remote work has expanded rapidly among knowledge workers over the past decade. "
            "This study surveyed 1,200 employees in finance, software and public administration.",
            "Productivity, measured as completed tasks per week, did not decline for employees working from home. "
            "Instead, the main costs were social: workers reported weaker ties with colleagues and fewer chances to learn informally.",
            "Workers who had a separate room for work reported clearer boundaries between job and family life. "
            "The absence of a commute was the benefit most often mentioned, saving an average of fifty minutes each day. "
            "Managers, by contrast, worried that they could no longer see who was struggling.",
            "Discussion. Organisations that adopted written communication norms and scheduled informal meetings "
            "reduced the sense of isolation that many remote employees described.",
        ],
    },
    "Garcia_Patel_Chen_2021_mobility.pdf": {
        "title": "Informal Transport Networks and Commuter Mobility in Metro Manila",
        "authors": "Ana Garcia, Ravi Patel and Wei Chen", "year": 2021, "first_page": 12,
        "pages": [
            "Abstract. Jeepneys and tricycles carry the majority of commuters in Metro Manila, yet their routes are rarely mapped. "
            "We combine GPS traces from 300 vehicles with commuter interviews.",
            "Route maps produced by volunteers proved more accurate than official franchise records in most districts. "
            "Commuters relied on landmarks and word of mouth rather than printed timetables or official signage.",
            "Transfers between modes added an average of twenty-two minutes to each trip and were the largest source of uncertainty. "
            "Integrating informal routes into journey planners could cut waiting times substantially for low-income commuters.",
        ],
    },
}


def make_pdf(path, spec):
    doc = pymupdf.open()
    for i, body in enumerate(spec["pages"]):
        page = doc.new_page(width=595, height=842)
        page.insert_text((60, 40), f"Journal of Applied Urban Studies  -  {spec['year']}", fontsize=8)
        y = 70
        if i == 0:
            page.insert_textbox(pymupdf.Rect(60, 70, 535, 130), spec["title"], fontsize=16, fontname="hebo")
            page.insert_text((60, 145), spec["authors"], fontsize=10)
            y = 170
        page.insert_textbox(pymupdf.Rect(60, y, 535, 780), body, fontsize=11, lineheight=1.5)
        page.insert_text((290, 815), str(spec["first_page"] + i), fontsize=9)
    doc.set_metadata({"title": spec["title"], "author": spec["authors"]})
    doc.save(path)


MANUSCRIPT = [
    ("h1", "Cities, Work and Everyday Mobility"),
    ("p", "This review brings together recent research on how people live and move in Southeast Asian cities."),
    ("h2", "Heat"),
    ("p", "Night-time heat is especially dangerous. As Smith and Jones (2020, p. 202) explain, “the body cannot "
          "recover from daytime heat stress” when nights stay warm. Green roofs and street trees lowered surface "
          "temperatures by up to four degrees in the districts we studied (Smith & Jones, 2020). Cooling should be seen "
          "as “a question of environmental justice rather than engineering alone” (Smith & Jones, 2020)."),
    ("h2", "Work"),
    ("p", "Working from home did not reduce output; the costs were mainly social, with weaker ties to colleagues "
          "(Lee, 2019). Workers who had a separate room for work reported clearer boundaries between job and family "
          "life. One study found that “the absence of a commute was the benefit most often mentioned” "
          "(Lee, 2019, p. 46). Managers also felt they lost visibility over struggling staff (Lee, 2018)."),
    ("h2", "Mobility"),
    ("p", "Volunteer-made jeepney maps were often more accurate than the government's own franchise records "
          "(Garcia et al., 2021, p. 13). Transfers are the biggest source of delay for commuters (Garcia, 2021). "
          "Digital tools are changing how commuters plan trips (Brown, 2018). As one planner put it, “nobody "
          "reads the timetables anyway, they just ask the driver”."),
    ("h2", "References"),
    ("ref", "Garcia, A., Patel, R., & Chen, W. (2021). Informal transport networks and commuter mobility in Metro "
            "Manila. Journal of Applied Urban Studies, 9(1), 12–14."),
    ("ref", "Lee, J. (2019). Remote work, productivity and the boundaries of the home office. "
            "Journal of Applied Urban Studies, 7(2), 45–48."),
    ("ref", "Nguyen, T. (2017). Wellbeing and the compact city. Urban Review, 3(4), 101–119."),
    ("ref", "Smith, A., & Jones, M. (2020). Urban heat islands and public health in Southeast Asian cities. "
            "Journal of Applied Urban Studies, 8(3), 201–204."),
]


def make_docx(path):
    d = docx.Document()
    for kind, text in MANUSCRIPT:
        if kind == "h1":
            d.add_heading(text, 1)
        elif kind == "h2":
            d.add_heading(text, 2)
        else:
            d.add_paragraph(text)
    d.save(path)


def main(root=ROOT):
    os.makedirs(os.path.join(root, "references"), exist_ok=True)
    for name, spec in REFS.items():
        make_pdf(os.path.join(root, "references", name), spec)
    make_docx(os.path.join(root, "Literature Review.docx"))
    return root


if __name__ == "__main__":
    print(main(sys.argv[1] if len(sys.argv) > 1 else ROOT))
