"""mac/make_probe_deck.py <out.pptx> [<out-rtl.pptx>] — the twelve-slide PowerPoint deck the Mac's real-app tests open
(legacy/test_mac_apps.py, SQ_TEST_PPTX; twelve, so a jump can have two digits). `./mac_dev.sh setup` runs it on
the build Mac through uv, so python-pptx is fetched for this one run and stays out of the app's own
environment."""
import sys

from pptx import Presentation

prs = Presentation()
for n in range(1, 13):
    slide = prs.slides.add_slide(prs.slide_layouts[5])      # "Title Only"
    slide.shapes.title.text = f"Slide {n}"
prs.save(sys.argv[1])
print("made", sys.argv[1])
if len(sys.argv) > 2:                    # the same deck saved right-to-left (PowerPoint reverses its arrow keys)
    prs.part._element.set("rtl", "1")
    prs.save(sys.argv[2])
    print("made", sys.argv[2])
