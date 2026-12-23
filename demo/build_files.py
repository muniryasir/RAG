"""Builds the demo documents and photos. Everybody and everything in them is invented.

Needs reportlab, FFmpeg, espeak-ng and the public-domain photos in PHOTOS (see demo/README.md):
    python demo/build_files.py path/to/original/photos
"""

import io
import random
import subprocess
import sys
import tempfile
from pathlib import Path

import docx
import pypdfium2 as pdfium
from PIL import Image, ImageChops, ImageFilter, ImageOps
from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table

HERE = Path(__file__).parent
OUT = HERE / "files"

# folder / new name: number in the PD12M collection
PHOTOS = {
    "skerrow-travel/bay-from-the-ridge": "001550525",
    "skerrow-travel/mountain-lake": "001600545",
    "skerrow-travel/glacier-valley": "001600367",
    "skerrow-travel/red-dusk": "001600322",
    "skerrow-travel/spring-forest": "001550395",
    "skerrow-travel/brick-path": "001600405",
    "skerrow-travel/harbour-tug": "001600360",
    "skerrow-travel/below-the-surf": "001700335",
    "skerrow-travel/city-lights-over-water": "001550622",
    "larkmere-tea/white-teapot": "001700495",
    "larkmere-tea/green-teapot": "001550219",
    "larkmere-tea/silver-strainer": "001550225",
    "larkmere-tea/yellow-cup": "001600122",
    "larkmere-tea/oxeye-daisy": "001550052",
    "larkmere-tea/chicory": "001550020",
    "larkmere-tea/thyme": "001550032",
    "larkmere-tea/bee-on-thistle": "001550051",
    "larkmere-tea/sunflower": "001600492",
    "gablewick-homes/brick-house-white-fence": "001600180",
    "gablewick-homes/blue-porch-house": "001600433",
    "gablewick-homes/thatched-cottage": "001600061",
    "gablewick-homes/blue-door": "001550365",
    "gablewick-homes/red-barn": "001550364",
    "gablewick-homes/corner-house": "001600118",
}

INK = HexColor("#1b1b1f")
BODY = ParagraphStyle("body", fontName="Times-Roman", fontSize=10.5, leading=15, textColor=INK, spaceAfter=5)
HEAD = ParagraphStyle("head", parent=BODY, fontName="Times-Bold", fontSize=11.5, spaceBefore=9, spaceAfter=3)
TITLE = ParagraphStyle("title", parent=BODY, fontName="Times-Bold", fontSize=17, leading=22, spaceAfter=10, alignment=TA_LEFT)
SMALL = ParagraphStyle("small", parent=BODY, fontSize=9, leading=12, textColor=HexColor("#55555c"))


def pdf(name: str, title: str, parts: list, small: str = "") -> bytes:
    flow = [Paragraph(title, TITLE)]
    if small:
        flow.append(Paragraph(small, SMALL))
    for p in parts:
        if isinstance(p, tuple):
            flow.append(Paragraph(p[0], HEAD))
            flow += [Paragraph(t, BODY) for t in p[1:]]
        elif isinstance(p, list):
            t = Table(p, hAlign="LEFT", spaceBefore=4, spaceAfter=6)
            t.setStyle([("FONT", (0, 0), (-1, 0), "Times-Bold", 10), ("FONT", (0, 1), (-1, -1), "Times-Roman", 10), ("LINEBELOW", (0, 0), (-1, -1), 0.4, HexColor("#b9b9c0"))])
            flow.append(t)
        else:
            flow.append(Paragraph(p, BODY))
    flow.append(Spacer(1, 6 * mm))
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, title=title, author="Demo file", invariant=1, leftMargin=24 * mm, rightMargin=24 * mm, topMargin=22 * mm, bottomMargin=22 * mm).build(flow)
    if name:
        path = OUT / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(buf.getvalue())
    return buf.getvalue()


def scan(name: str, source: bytes) -> None:
    """Prints and re-scans a PDF: pictures of pages, slightly crooked, with paper grain and no text layer."""
    rnd, pages = random.Random(7), []  # noqa: S311
    doc = pdfium.PdfDocument(source)
    for page in doc:
        im = page.render(scale=170 / 72).to_pil().convert("L")
        im = im.rotate(rnd.uniform(-0.8, 0.8), Image.BICUBIC, fillcolor=250).filter(ImageFilter.GaussianBlur(0.5))
        noise = Image.effect_noise(im.size, 14).point(lambda v: 235 + (v - 128) // 6)
        pages.append(ImageChops.multiply(im, noise))
    pages[0].save(OUT / name, "PDF", save_all=True, append_images=pages[1:], resolution=170, quality=60)


def word(name: str, title: str, parts: list) -> None:
    d = docx.Document()
    d.add_heading(title, 0)
    for p in parts:
        if isinstance(p, tuple):
            d.add_heading(p[0], 1)
            for t in p[1:]:
                d.add_paragraph(t)
        else:
            t = d.add_table(rows=0, cols=len(p[0]), style="Light Grid Accent 1")
            for row in p:
                for cell, text in zip(t.add_row().cells, row, strict=True):
                    cell.text = text
    d.save(OUT / name)


def skerrow() -> None:
    pdf(
        "skerrow-travel/Photo licence SKR-014 Halvorsen.pdf",
        "Photography Licence Agreement SKR-014",
        [
            "This agreement is made on 20 February 2026 between Ines Halvorsen Photography (the Licensor) and Halden &amp; Rye Ltd (the Agency), acting for Skerrow Travel (the Client).",
            ("1. Licensed Images", 'The Licensor licenses two photographs: "Bay from the ridge" (file bay-from-the-ridge.jpg) and "Mountain lake" (file mountain-lake.jpg), together the Images.'),
            ("2. Permitted Media", "2.1 The Client may use the Images on its own website, in email newsletters and on its organic and paid social media channels.", "2.2 Television, cinema, radio, out-of-home and print advertising are not included. Any such use needs a separate written licence and a further fee."),
            ("3. Territory", "The licence covers the United Kingdom and Ireland. Worldwide visibility of the Client's own website and social channels is not a breach of this clause."),
            ("4. Term", "The licence starts on 1 March 2026 and ends on 28 February 2027. The Client must take the Images down from all channels within 14 days of the end date."),
            ("5. Credit", 'Where a credit is customary, it must read "Photo: Ines Halvorsen".'),
            ("6. Changes to the Images", "Cropping and colour correction are allowed. The Images must not be combined with other pictures or altered by generative tools without the Licensor's written consent."),
            ("7. Fee", "The Agency will pay a single fee of £1,450 plus VAT within 30 days of invoice."),
            ("8. Exclusivity", "The licence is non-exclusive. The Licensor may license the Images to others, except to another travel company in the Territory during the Term."),
            "Signed for the Licensor: I. Halvorsen. Signed for the Agency: M. Rye, Head of Production.",
        ],
        "Demo document. All names are fictional.",
    )
    scan(
        "skerrow-travel/Blue Fathom stock licence (signed scan).pdf",
        pdf(
            "",
            "Stock Image Licence BF-22071",
            [
                "Licensor: Blue Fathom Stock. Licensee: Halden &amp; Rye Ltd, for the benefit of its client Skerrow Travel.",
                ("1. Image", 'One photograph titled "Below the surf" (file below-the-surf.jpg), library number 22071.'),
                ("2. Rights Granted", "The Licensee may use the image in all media, including television, cinema, online video, print and out-of-home advertising, for the Client named above."),
                ("3. Territory", "Worldwide."),
                ("4. Term", "Two years from 1 June 2025 to 31 May 2027."),
                ("5. Restrictions", "The image must not be used to advertise alcohol, tobacco or gambling. It must not be resold, sub-licensed or used as part of a logo."),
                ("6. Number of Copies", "There is no limit on the number of copies or impressions."),
                "Signed: T. Okoro for Blue Fathom Stock, 28 May 2025.",
            ],
            "Demo document. All names are fictional.",
        ),
    )
    pdf(
        "skerrow-travel/Skerrow brand guidelines.pdf",
        "Skerrow Travel Brand Guidelines",
        [
            ("Our voice", "Skerrow speaks like a friend who grew up on the coast: calm, precise and never breathless. We say what a place is like in the rain as well as in the sun. Avoid superlatives such as 'ultimate', 'must-see' and 'hidden gem'."),
            ("Logo", "Keep clear space around the logo equal to the height of the letter S. The smallest size is 24 mm in print and 96 pixels on screen. Never place the logo over a face, a horizon line or a busy part of a photograph."),
            ("Colour", "Four colours carry the brand. Tide is used for backgrounds and Lantern only for calls to action."),
            [["Name", "Hex", "Use"], ["Tide", "#12343B", "Backgrounds, headlines"], ["Slate Foam", "#C9D6D3", "Panels, captions"], ["Lantern", "#F2A541", "Buttons and links only"], ["Chalk", "#FAF7F0", "Page background"]],
            ("Photography", "Choose wide, quiet landscapes with natural light and a visible sense of weather. People are small in the frame or absent. No drone shots straight down, no heavy filters and no added sun flares."),
            ("Typography", "Headlines are set in Marlowe Serif Medium. Body text is set in Inter Regular at 16 pixels or larger on screen."),
            ("Accessibility", "Text over a photograph needs a contrast ratio of at least 4.5 to 1. Every image published online needs alternative text of no more than 140 characters."),
        ],
        "Version 3.1, January 2026. Demo document.",
    )
    word(
        "skerrow-travel/Spring coast campaign brief.docx",
        "Spring Coast Campaign: Creative Brief",
        [
            ("Background", "Skerrow's bookings for April and May fell by 11 per cent last year while summer grew. The client wants people in the UK to think of the coast as a spring trip, not only a summer one."),
            ("Objective", "Raise spring bookings by 15 per cent against 2026. The secondary measure is newsletter sign-ups, with a target of 9,000."),
            ("Audience", "Couples and friends aged 35 to 60 who take two or three short breaks a year and book six to eight weeks ahead."),
            ("Message", "The coast is quieter, cheaper and just as beautiful before June."),
            ("Channels and dates", "The website and social launch is on 2 March 2027. A 20-second television spot is under discussion for the week of 15 March 2027 on UK regional channels. Posters are planned at 40 railway stations from 22 March 2027."),
            [["Channel", "Format", "Budget"], ["Paid social", "6 stills, 3 short videos", "£48,000"], ["Television", "20-second spot, UK regions", "£120,000"], ["Stations", "40 six-sheet posters", "£36,000"], ["Email", "4 newsletters", "£6,500"]],
            ("Pictures", "The client loves the photo Bay from the ridge and wants it to lead the campaign in every channel. Production must check its licence before the television spot is booked."),
            ("Approvals", "Final artwork is due on 12 February 2027. Approvals go to Priya Nair, Marketing Director at Skerrow Travel."),
        ],
    )


def larkmere() -> None:
    pdf(
        "larkmere-tea/Product photography buyout LT-2026-03.pdf",
        "Product Photography Agreement LT-2026-03",
        [
            "Between Tobias Quill Studio (the Photographer) and Larkmere Tea Company Ltd (the Company), dated 9 January 2026.",
            ("1. Work", 'The Photographer has produced studio photographs titled "White teapot" (file white-teapot.jpg), "Green teapot" (file green-teapot.jpg) and "Silver strainer" (file silver-strainer.jpg).'),
            ("2. Buyout", "On full payment, the Company receives a perpetual, worldwide licence to use the photographs in all media now known or later invented, including packaging, television and out-of-home advertising."),
            ("3. Exclusivity", "The licence is exclusive. The Photographer will not license the photographs to any other tea, coffee or homeware brand."),
            ("4. Transfer", "The Company may let its agencies and retailers use the photographs to promote Larkmere products. It may not sell or give the photographs to third parties for their own purposes."),
            ("5. Portfolio Use", "The Photographer may show the photographs in a printed and online portfolio from 1 April 2026."),
            ("6. Fee", "£5,200, paid in full on 30 January 2026."),
        ],
        "Demo document. All names are fictional.",
    )
    pdf(
        "larkmere-tea/Editorial licence Bee on thistle.pdf",
        "Editorial Image Licence",
        [
            "Licensor: Wren &amp; Sedge Nature Library. Licensee: Larkmere Tea Company Ltd. Reference WS-5518.",
            ("1. Image", '"Bee on thistle" (file bee-on-thistle.jpg).'),
            ("2. Permitted Use", "Editorial use only: articles and posts on the Larkmere Journal blog that inform readers about pollinators. The image must not be used in advertising, on packaging or to promote a product."),
            ("3. Territory", "Worldwide, online only."),
            ("4. Term", "Twelve months from 1 October 2025 to 30 September 2026. After that date the image must be removed from the blog or the licence renewed."),
            ("5. Credit", 'The credit "Wren &amp; Sedge Nature Library" must appear next to the image.'),
        ],
        "Demo document. All names are fictional.",
    )
    word(
        "larkmere-tea/Autumn range copy and codes.docx",
        "Autumn Range 2026: Product Codes and Pack Copy",
        [
            ("Products", "Use these codes on every order, mock-up and artwork file. The code goes in the bottom-left corner of the pack dieline."),
            [["Code", "Blend", "Pack size", "Caffeine"], ["LT-204", "Smoked Orchard", "80 g loose leaf", "Medium"], ["LT-207", "Chicory & Oat", "20 bags", "None"], ["LT-211", "Garden Thyme", "50 g loose leaf", "None"], ["LT-219", "Night Harbour", "80 g loose leaf", "High"]],
            ("Front of pack", "Name of the blend, one line of description and the net weight. Descriptions have at most nine words and never make a health claim."),
            ("Health claims", "Do not write that any tea cures, prevents or treats a condition. 'Calming', 'detox' and 'immune-boosting' are not allowed on packs or in ads. 'A quiet cup for the evening' is fine."),
            ("Allergens", "LT-207 contains oats, which are a source of gluten. The word 'oats' must be in bold in the ingredients list."),
            ("Printing", "Artwork goes to the printer by 14 August 2026. Cartons are printed in two colours: Larkmere Green, Pantone 5535 C, and Cream, Pantone 7499 C."),
        ],
    )


def gablewick() -> None:
    pdf(
        "gablewick-homes/Property release Blue door.pdf",
        "Property Release",
        [
            'I am the owner of the cottage shown in the photograph "Blue door" (file blue-door.jpg). I give Gablewick Homes Ltd and its agency Halden &amp; Rye Ltd permission to use the photograph as set out below.',
            ("1. Permitted Use", "The Gablewick Homes website, its printed brochures and its own social media pages."),
            ("2. Privacy", "The house number must be removed or blurred. The address, the village and my name must not be published."),
            ("3. Term", "This permission starts on 1 January 2026 and ends on 31 December 2026. I may renew it in writing."),
            ("4. Not Permitted", "The photograph must not be used on billboards, on television or in any advertisement that suggests the cottage is for sale."),
            "Signed: R. Ashdown, 18 December 2025.",
        ],
        "Demo document. All names are fictional.",
    )
    pdf(
        "gablewick-homes/Show home photography agreement.pdf",
        "Show Home Photography Agreement GH-31",
        [
            "Between Corbel &amp; Lane Photography (the Photographer) and Gablewick Homes Ltd (the Company), dated 3 March 2026.",
            ("1. Photographs", '"Brick house, white fence" (file brick-house-white-fence.jpg), "Thatched cottage" (file thatched-cottage.jpg) and "Red barn" (file red-barn.jpg).'),
            ("2. Licence", "The Company may use the photographs in online property listings, on its website, in brochures and in regional newspaper advertising."),
            ("3. Territory", "The United Kingdom only."),
            ("4. Term", "Three years from 1 April 2026 to 31 March 2029."),
            ("5. Out-of-home and broadcast", "Billboards, bus sides and television may be added for a further £900 for each photograph. The Company must ask in writing before such use."),
            ("6. Editing", "The Company may remove bins, cars and road signs. It must not change the building itself in a way that would mislead a buyer."),
        ],
        "Demo document. All names are fictional.",
    )
    (OUT / "gablewick-homes/Kick-off meeting notes.md").write_text("""# Gablewick Homes kick-off, 11 November 2026

Present: Dana Whitlock (Gablewick), Marcus Rye, Leila Osei (Halden & Rye)

## Decisions

- The new brochure is 24 pages, A5, on uncoated paper. Print run: 6,000 copies.
- Lead image: the thatched cottage. Second choice: the brick house with the white fence.
- The tagline "Built to be lived in" stays until the end of 2027.

## Open questions

- Dana wants the blue door photo on the brochure cover. The brochure is printed in February 2027, so Leila will check whether the owner's permission still covers it.
- Nobody could find a licence for the corner house or the blue porch house. Don't use either until we have one.

## Next steps

- Leila sends the image shortlist by 25 November 2026.
- Marcus gets three printing quotes by 2 December 2026.
""")


def recordings() -> None:
    """A slide show and a voice message, spoken by a synthetic voice (needs FFmpeg and espeak-ng)."""

    def say(text: str, dest: Path, voice: str) -> None:
        subprocess.run(["espeak-ng", "-v", voice, "-s", "140", "-w", str(dest), text], check=True)

    def ffmpeg(*args) -> None:
        subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)

    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        say(
            "Night Harbour. A smoked black tea for the end of a long day. Pour the water just off the boil, and wait four minutes."
            " Night Harbour, new this autumn from Larkmere Tea.",
            tmp / "tea.wav",
            "en-gb",
        )
        slides = [OUT / "larkmere-tea" / f"{n}.jpg" for n in ("white-teapot", "silver-strainer", "yellow-cup")]
        inputs = [x for s in slides for x in ("-loop", "1", "-t", "5", "-i", s)]
        size = "scale=960:540:force_original_aspect_ratio=increase,crop=960:540,setsar=1,fps=24"
        joined = ";".join(f"[{i}]{size}[v{i}]" for i in range(3)) + ";[v0][v1][v2]concat=n=3:v=1[v]"
        video = ["-c:v", "libx264", "-crf", "30", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
        sound = ["-map", "3:a", "-c:a", "aac", "-b:a", "64k"]
        out = OUT / "larkmere-tea/Night Harbour teaser rough cut.mp4"
        ffmpeg(*inputs, "-i", tmp / "tea.wav", "-filter_complex", joined, "-map", "[v]", *video, *sound, out)
        say(
            "Hello, this is Priya from Skerrow Travel. Three things from this morning. First, the newsletter goes out on the ninth of"
            " February, not the second. Second, please drop the word escape from the headline. Third, our budget for station posters"
            " is now thirty thousand pounds. Thank you, goodbye.",
            tmp / "call.wav",
            "en-gb-x-rp",
        )
        ffmpeg("-i", tmp / "call.wav", "-b:a", "48k", OUT / "skerrow-travel/Voice message from Priya.mp3")


def photos(source: Path) -> None:
    for name, number in PHOTOS.items():
        im = ImageOps.exif_transpose(Image.open(source / f"{number}.jpg")).convert("RGB")
        im.thumbnail((1600, 1600), Image.LANCZOS)
        path = OUT / f"{name}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        im.save(path, quality=82, optimize=True)  # saved without EXIF, so no location or camera data


if __name__ == "__main__":
    photos(Path(sys.argv[1]))
    skerrow()
    larkmere()
    gablewick()
    recordings()
