---
name: Hamsa Reviews
description: A window placard for a local business. The verdict fills the top of the page in one colour, and the reasons sit on white sheets below it.
colors:
  ground: "#EDF1F1"
  sheet: "#FFFFFF"
  ink: "#14201D"
  ink-2: "#48554F"
  line: "#CBD4D3"
  line-strong: "#7C8A87"
  action: "#1D3FBB"
  action-hover: "#15309A"
  action-tint: "#E6EBFB"
  unread: "#CFDCE0"
  go: "#1B7446"
  go-tint: "#DFF1E6"
  caution: "#FFC61A"
  caution-tint: "#FFF3CC"
  stop: "#AE2A19"
  stop-tint: "#FBE6E2"
  filtered: "#A9B8BC"
typography:
  rating:
    fontFamily: "Libre Franklin, Arial, sans-serif"
    fontSize: "148px"
    fontWeight: 800
    fontVariation: "tnum"
  verdict:
    fontFamily: "Libre Franklin, Arial, sans-serif"
    fontSize: "68px"
    fontWeight: 800
  headline:
    fontFamily: "Libre Franklin, Arial, sans-serif"
    fontSize: "26px"
    fontWeight: 800
  title:
    fontFamily: "Libre Franklin, Arial, sans-serif"
    fontSize: "18px"
    fontWeight: 700
  body:
    fontFamily: "Libre Franklin, Arial, sans-serif"
    fontSize: "16px"
    fontWeight: 400
  label:
    fontFamily: "Libre Franklin, Arial, sans-serif"
    fontSize: "14px"
    fontWeight: 600
rounded:
  control: "8px"
  sheet: "14px"
spacing:
  s1: "4px"
  s2: "8px"
  s3: "12px"
  s4: "16px"
  s5: "24px"
  s6: "32px"
  s7: "48px"
  s8: "64px"
components:
  button-primary:
    backgroundColor: "{colors.action}"
    textColor: "{colors.sheet}"
    rounded: "{rounded.control}"
  button-primary-hover:
    backgroundColor: "{colors.action-hover}"
  sheet:
    backgroundColor: "{colors.sheet}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sheet}"
  band-unread:
    backgroundColor: "{colors.unread}"
    textColor: "{colors.ink}"
  band-go:
    backgroundColor: "{colors.go}"
    textColor: "{colors.sheet}"
  band-caution:
    backgroundColor: "{colors.caution}"
    textColor: "{colors.ink}"
  band-stop:
    backgroundColor: "{colors.stop}"
    textColor: "{colors.sheet}"
---

# Design System: Hamsa Reviews

The tokens live in `frontend/src/styles/tokens.css`. If this file and that one disagree, fix whichever is wrong in the same change. The approved mockups are in `docs/design/`, and the two directions that lost ("Route" and "Questions first") are in `docs/design/archive/`.

## Overview

**Creative North Star: "The window placard"**

The page borrows from the inspection grade taped inside a restaurant window: a coloured card you can read from the pavement, with the inspector's notes behind it. The band at the top carries the verdict, the rating and one sentence of reasons. Everything a visitor might check afterwards sits on plain white sheets.

It is a tool people open for a minute, often on a phone outside the business, so the answer comes before any explanation of how it was reached. The site is light only.

## Colors

- The band takes the colour of the verdict: `go`, `caution` or `stop`. Text on it is white on `go` and `stop`, and `ink` on `caution`.
- `unread`, the grey blue, means nothing has been judged yet. Home, setup, progress and "not enough reviews" use it.
- `action` blue belongs to things you can press and to progress. It is never decoration.
- `filtered` is the bar colour for reviews the models left out, always beside `ink` for genuine ones.
- Verdict colours do not appear alone: the verdict is also written in words, and serious problems carry an icon and the word "Serious".

## Typography

One family, Libre Franklin, served from the site itself in weights 400 to 800. The fallback is Arial resized to the same proportions so the text does not move when the font arrives.

- The verdict is 68px on a wide screen and 43px on a phone. The rating is 148px and 80px.
- Working sizes are 14, 15, 16, 18, 22 and 26px. Weight does more than size inside a sheet.
- Figures are tabular wherever they line up in a column.
- Sentence case everywhere, including buttons and table headings.

## Layout

- Spacing steps are 4, 8, 12, 16, 24, 32, 48 and 64px.
- The brief is two columns: problems on the left, questions to ask on the right. Below 860px it becomes one.
- Breakpoints are 1080, 860, 640 and 360px.
- Nothing scrolls sideways at any width, including with very long names.

## Elevation & Depth

Flat. Sheets are separated from the ground by colour and radius. Shadows are reserved for things that float over the page: menus, popovers, the reviewer drawer and the photo viewer.

## Shapes

Controls have an 8px radius and sheets 14px (12px on a phone). The open tab is the ground colour, so it joins the page below the band.

## Components

- **Band.** Business name, verdict, one sentence, rating, three facts, the Share and Run again buttons, then the tabs.
- **Sheet.** One subject each. No sheet inside a sheet; use a line to divide.
- **Red flag.** Title, what happened, how often, the latest date and a link that opens the reviews behind it. Recent problems come first, under a "Last 6 months" tag.
- **Question.** A checkbox, the question and the reason to ask it. Ticks are for the visitor: they last while the report is open and are not saved.
- **Review label.** A button that shows the model's reasons under the mouse, and keeps them open on a click, a tap or Enter.
- **Rating tile.** The band in miniature, used in the directory.

Built on Base UI through shadcn/ui sources, adapted by hand in `frontend/src/components/ui/`.

## Do's and Don'ts

- Do link every claim in the brief to the reviews behind it.
- Do say what is missing. A failed site or a thin sample gets a sentence on the page.
- Do keep touch targets at 44px or more and focus visible on all of them.
- Do honour `prefers-reduced-motion`; motion only shows where something came from.
- Don't say a business bought or faked reviews. Report what the models judged and what the dates show.
- Don't use a gradient, a glow or a second typeface.
- Don't use a verdict colour for anything except a verdict or a serious problem.
