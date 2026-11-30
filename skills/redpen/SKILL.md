---
name: redpen
description: Send a plan, spec or draft to the user's tablet and wait for their handwritten review. Use when the user asks to review something "on the iPad", "on paper", "with a pen", or says "redpen it"; or before acting on a plan they asked to approve first.
---

# redpen: review on the tablet

The user reads your document on a tablet, marks it up with a pen, and taps
**Done**. You get back an image of each page with their red ink on it.

## Steps

1. Write the document as Markdown in a file. Start with a `#` heading: it
   becomes the title. Keep it short and scannable; the reviewer reads it on a
   page, not a screen.
   - Number the steps, so the reviewer can write "3?" or "skip 4".
   - Put decisions they need to make in their own section, near the top.
   - Avoid wide tables and long code blocks; the page is about 100
     characters wide.
2. Send it:

   ```bash
   redpen send plan.md
   ```

   It prints the document's ID. The user's hub, a computer running
   `redpen serve`, collects it over Open Machine and shows it on their
   tablet. If `redpen wait` keeps waiting and the user says nothing has
   appeared, ask them to add this machine to the hub with
   `--machine <this machine>.om`.
3. Tell the user, in one line, that the document is on the tablet.
4. Wait for the review. Run this in the background, so the user can keep
   talking to you meanwhile:

   ```bash
   redpen wait <id>
   ```

5. When it returns, read **every image path it lists** with your file-reading
   tool. Pages it does not list have no marks. If it fails because the hub
   could not typeset the document, fix the Markdown it names and send again.

## Reading the marks

The red ink is the reviewer's; everything else is your document.

- **Circle or underline** with no text: "look at this" or "I have a question
  here". Look for a note nearby or an arrow leading to one.
- **Arrow** from a mark to text in the margin: the text is about the marked
  words.
- **Strike-through**: remove this step or sentence.
- **`?`**: they doubt it or want the reason.
- **`✓` or `OK`**: approved as written.
- **`NO`, `X`**: do not do this.

Before you act, write back a short list: each mark, what you read it as, and
what you will change. Quote the handwriting as you read it; if you cannot read
a word, say so and ask, rather than guessing.

If `redpen wait` says there are no marks, the reviewer approved the document as
written.

## After the review

- Answer every question they wrote, in your reply.
- If they changed the plan, update it. Send the new version with
  `redpen send` only if they asked to see it again or the change is large;
  otherwise go ahead.
- Never treat the review as approval of anything that is not in the
  document.
