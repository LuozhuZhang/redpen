// One redpen document: the agent's Markdown, typeset for a tablet held
// upright (3:4), with a wide right margin to write in.
#import "@preview/cmarker:0.1.10"

#let title = sys.inputs.at("title", default: "Untitled")
#let doc-id = sys.inputs.at("id", default: "")
#let ink = rgb("#b71c1c")
#let muted = luma(120)

#set document(title: title)
#set page(
  width: 180mm,
  height: 240mm,
  fill: white,
  margin: (left: 14mm, right: 44mm, top: 20mm, bottom: 16mm),
  header: context [
    #set text(size: 7.5pt, fill: muted, font: ("Inter", "Helvetica Neue", "PingFang SC", "Noto Sans CJK SC"))
    #block(width: 100% + 30mm, below: 0pt)[
      #grid(columns: (1fr, auto), align: horizon,
        [#box(fill: ink, inset: (x: 3pt, y: 1.5pt), radius: 1.5pt, text(fill: white, weight: "bold")[REDPEN]) #h(4pt) #title],
        [#doc-id],
      )
      #v(-3pt)
      #line(length: 100%, stroke: 0.4pt + luma(200))
    ]
  ],
  footer: context [
    #set text(size: 7.5pt, fill: muted)
    #h(1fr) #counter(page).display("1 / 1", both: true) #h(1fr)
  ],
  background: context [
    // The margin to write in: a faint rule and a hint on the first page.
    #place(top + right, dx: -40mm, dy: 22mm,
      line(angle: 90deg, length: 240mm - 40mm, stroke: (paint: luma(225), thickness: 0.5pt, dash: "dashed")))
    #if counter(page).get().first() == 1 {
      place(top + right, dx: -7mm, dy: 26mm, box(width: 29mm,
        text(size: 7pt, fill: luma(160), style: "italic")[Circle, strike or write here. Tap Done when finished.]))
    }
  ],
)

#set text(font: ("Libertinus Serif", "PingFang SC", "Noto Sans CJK SC"), size: 11pt, lang: "en")
#set par(justify: false, leading: 0.62em, spacing: 0.95em)
#show heading: set text(font: ("Inter", "Helvetica Neue", "PingFang SC", "Noto Sans CJK SC"), weight: "bold")
#show heading.where(level: 1): set text(size: 17pt)
#show heading.where(level: 2): set text(size: 13pt)
#show heading.where(level: 3): set text(size: 11.5pt)
#show heading: it => block(above: 1.3em, below: 0.7em, it)
#show raw: set text(font: ("DejaVu Sans Mono", "PingFang SC", "Noto Sans CJK SC"), size: 8.8pt)
#show raw.where(block: true): it => block(fill: luma(246), inset: 7pt, radius: 3pt, width: 100%, it)
#show raw.where(block: false): it => box(fill: luma(242), inset: (x: 2pt), outset: (y: 2pt), radius: 2pt, it)
#show quote.where(block: true): it => block(stroke: (left: 2pt + luma(200)), inset: (left: 8pt, y: 3pt), text(fill: luma(70), it.body))
#set table(stroke: 0.5pt + luma(190), inset: 5pt)
#show link: set text(fill: rgb("#1a4f9c"))

// Images are not sent with the Markdown, so each shows as its description.
#let image-placeholder(source, alt: none, ..rest) = box(
  stroke: (paint: luma(190), dash: "dashed"), inset: 6pt, radius: 3pt,
  text(size: 9pt, fill: muted)[Image: #if alt != none and alt != "" { alt } else { source }],
)

#cmarker.render(read("source.md"), raw-typst: false, scope: (image: image-placeholder))
