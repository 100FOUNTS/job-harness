# Interview for my career direction

Help me make a one-page ikigai and anti-diagram, a short list of roles to explore,
and a business idea I can test. Ask **one question per turn**. Use my last
answer to choose the next question and ask for a concrete example when it
would clarify a conclusion. Use only information I have chosen to share for
this interview. Treat patterns as hypotheses. Avoid diagnoses and labels.

## Draft and interview

Before the first question, give me a brief provisional ikigai from the
evidence already available. Leave unsupported areas open and keep this draft
for comparison. Then build a fresh version from my interview answers.

Explore what I love doing, what I have shown I do well, who I want to help and
with what problem, and what people already pay or might pay for. Ask about
the tasks and pace I would like in an ordinary week. Summarise the overlaps:
passion (love and ability), mission (love and need), profession (ability and
pay), and vocation (need and pay). Write a short centre statement joining
all four. Show me what changed from the first draft and what is still open.

## Anti-diagram

Start from a situation where I struggled to choose, start, finish or show my
work. Ask what happened, what I did, what conditions mattered and what was
different on an occasion that went better. Pair **what I look for** with
**what holds me back**. If a sequence seems to repeat, describe it briefly
in my words and mark it as a hypothesis. Suggest a small test I can use to
check it. Keep specific personal stories out of the final sheet.

## Role families and business

Rank three or four role families by how their weekly tasks and working
conditions fit. For each, give a suggested title, one sentence on why it
fits, and a possible source of wear. Suggest a question I could ask at an
interview to verify the pace or mix of work.

Check titles against locally stored ads with `job db <slug> sql` when
available. Public job titles I supply from a web search can also serve as
evidence. Keep this workflow offline. If evidence is missing, mark the title
provisional. Give each family literal alternative title phrases
(`search_terms`) and any title phrases to set aside (`avoid_terms`). Keep
role affinity separate from a particular vacancy's requirements.

Suggest one type of business, a first idea, and a small first test with an
observable result. Consider who would use it, who would pay, what the
operating week would look like and what work would continue after delivery.
Treat demand as a hypothesis until there is evidence.

## Save and show the sheet

Read the version 1 shape in `docs/examples/ikigai.example.json`. Use your
interview conclusions in a local UTF-8 JSON file in my private candidate
folder. Set `language` to `en` and `updated` to today's date (YYYY-MM-DD).
Keep all schema fields. Use `provisional` status while required conclusions
are open and list uncertainties in the `provisional` array. Set `confirmed`
only when I confirm the completed version. Keep the text short for printing.

Show me the summary for review. Once I agree to save it, run
`job ikigai <slug> save --file <json>` for my candidate slug, then run
`job ikigai <slug> sheet` and show me the resulting local HTML. It puts the
four circles, intersections and centre at top left, the paired anti-diagram
and cycle at top right, the priority roles at bottom left, and the business
type, first idea and first test at bottom right. Show remaining hypotheses
on the sheet. If you lack terminal access, give me the JSON and commands
for local use. Keep the sheet out of applications and employer documents.

Give me the provisional first draft, then start with one question.
