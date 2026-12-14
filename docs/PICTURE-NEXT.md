# Picture reading: next steps (design only, nothing built)

## 1. Two-step reading

**Now:** one request per picture reads kind, text and connectors together.

**Proposed:**

1. **Classify.** One small request per picture returns:
   - kind: architecture, data flow, sequence, screenshot, table, scanned page, whiteboard, photo or logo;
   - quality: clean, readable with doubt, or unreadable;
   - whether it is marked draft or superseded.
2. **Read** with a prompt for that kind:

| Kind | What the prompt asks for |
|---|---|
| Architecture, data flow | nodes with shape and fill, the legend, connectors with arrow direction and label |
| Sequence | participants and ordered messages |
| Table or screenshot of a table | rows and columns |
| Scanned page | paragraphs and lists, in reading order |
| Whiteboard | what a diagram prompt asks for; every connector stays unverified |
| Photo, logo, unreadable | nothing: skip the second request and list it on coverage |

- **Why:** shorter prompts per kind, and no cost for pictures with nothing to read.
- **Cost:** one more small request per picture that is read.
- **Evidence:** unchanged. It still points to the picture, element and label.
- **Measure first:** picture-only recall and misread labels, one step against two, on the same pictures.

## 2. Correcting reading errors against known names

After reading, compare each label with the glossary and with entities already found in text.

- Correct only a close match that is unique: one or two character edits, or a confusion such as rn/m, l/1 or O/0.
- Never correct across digits or size words. "v1" and "v2" are different things, and so are "mini" and the base model.
- Keep the label as read in the evidence, and record the correction as an inferred claim with its rule.
- A label with no close match stays as read and unverified.
- **Never put the entity list in the prompt.** The model would then "see" names that are not in the picture, and a
  picture would stop being independent evidence.

## 3. Optional Azure AI Document Intelligence step

Use it for scanned pages and table screenshots only. It returns text with positions; diagrams still need the vision
model, because connectors and shapes are the point there.

**Which model:**
- **Read:** text lines in reading order. Enough for scanned prose.
- **Layout:** adds tables, headings and selection marks. Needed for table screenshots and scanned requirement tables.

**Cost** (public list price, pay as you go, US East, checked on 2026-12-14; your region and agreement may differ):

| Model | Price per 1,000 pages |
|---|---|
| Read | $1.50 (first 1 million pages a month), then $0.60 |
| Layout | $10.00 |

- A picture counts as one page. A pack with 5 scanned pages or table pictures costs under $0.01 with Read, and about
  $0.05 with Layout.
- A free tier (F0) covers 500 pages a month. Check its size and page limits before relying on it.

**Setup (you would do this):**
1. In the Azure portal, create a "Document Intelligence" resource.
2. Put its endpoint and key in `azure.env` yourself, for example `AZURE_DOCINTEL_ENDPOINT` and `AZURE_DOCINTEL_KEY`.
3. Keep it optional: without those settings the engine works as it does now.

**Work in the engine:**
- A small REST client, so no new package is needed.
- A record and replay cache keyed by the picture's hash.
- The same consent rule as model calls: nothing is sent without `--live-consent`.
- The result becomes `image_ocr` units, so the rest of the pipeline is unchanged.

**Data handling:** pictures would go to a second Azure service. Confirm that is acceptable for real documents.

**Recommendation:** try section 2 first, since it costs nothing per run. Add Document Intelligence only if scanned
pages or table pictures still lose content.
