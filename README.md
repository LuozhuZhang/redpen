# redpen

**Review your agent's plans with a pen.**

Your coding agent writes a plan and sends it to your iPad. You read it like
paper: circle, strike, scribble a question in the margin, tap **Done**. The
agent reads your marks and carries on.

<p align="center">
  <img src="docs/ipad-review.png" width="560" alt="A plan on an iPad, with a word circled, an arrow to “cron?” in the margin, and a step struck out with “NO”.">
</p>

- **No app to install on the tablet.** It's a web page in Safari. Apple Pencil
  writes, your finger scrolls.
- **No cloud and no model API.** Everything stays on your computer. Your agent
  reads your handwriting itself, from an image of each page.
- **One small dependency.** Python's standard library, and
  [Typst](https://typst.app) to typeset the pages.

## How it works

```
 your agent ── redpen send plan.md ──▶ your computer ──▶ tablet (Safari)
      ▲                                (redpen serve)      you write, tap Done
      └──────── redpen wait <id> ◀──── page images with your ink ◀──┘
```

1. `redpen send` typesets the Markdown into pages, with a wide right margin to
   write in.
2. `redpen serve` shows them on the tablet. New documents appear in the inbox
   by themselves.
3. **Done** sends each page back as an image, with your ink on it.
4. `redpen wait` returns the images of the pages you marked. Your agent reads
   them and answers.

This is what the agent gets back:

<p align="center">
  <img src="docs/agent-sees.png" width="420" alt="The same page as a flat image, with the red marks on it.">
</p>

## Install

You need macOS or Linux, Python 3.10 or later, and a tablet or phone on the
same Wi-Fi.

```bash
brew install typst
git clone https://github.com/LuozhuZhang/redpen.git
pipx install ./redpen
```

(Without Homebrew, see [Typst's install options](https://github.com/typst/typst#installation).
`uv tool install ./redpen` works in place of `pipx`.)

The first `redpen send` downloads one Typst package,
[cmarker](https://typst.app/universe/package/cmarker), which turns Markdown
into Typst. After that, everything works offline.

### Teach your agent

For Claude Code, copy the skill:

```bash
mkdir -p ~/.claude/skills
cp -r redpen/skills/redpen ~/.claude/skills/
```

For another agent, point it at [skills/redpen/SKILL.md](skills/redpen/SKILL.md);
it is plain instructions.

## Pair your tablet

Start the server on your computer:

```bash
redpen serve --lan
```

It prints a link with your key, such as
`http://192.168.1.20:8787/?key=…`. Open it on the iPad once. Safari keeps the
key, so from then on `http://192.168.1.20:8787` is enough; add it to your
Favorites. (A Home Screen web app keeps its own cookies, so it would need the
link with the key again.)

Lost the link? `redpen link --lan` prints it again.

If the tablet can't connect:

- Check that both are on the same Wi-Fi network.
- On a Mac, the first `redpen serve --lan` may ask whether Python may accept
  incoming connections. Allow it.
- A VPN or proxy on either device can block local traffic. Allow local
  network access in its settings, or turn it off while you review.

## Use it

Ask your agent:

> Write a plan for moving the nightly eval to the GPU box, and redpen it
> before you start.

It runs `redpen send`, tells you the plan is on the tablet, and waits. When
you tap **Done**, it reads your marks, tells you how it read each one, and
goes on.

You can also drive it by hand:

```bash
redpen send plan.md          # prints an ID
redpen wait 20261130-185706-fbcd
```

### On the tablet

| Control | Does |
| --- | --- |
| **Pen** | Write. Apple Pencil pressure sets the line width. |
| **Eraser** | Touch a stroke to remove it. |
| **Undo** | Takes back the last stroke or erase. |
| **Finger draws** | Off: your finger scrolls, and only the Pencil writes. On: your finger writes too (for a phone, or a tablet without a pen). |
| **Done** | Sends every page back, with your marks. With no marks, it approves the document as written. |

Your marks are saved in the browser as you go, so a reload or a closed tab
loses nothing until you tap **Done**. A document is sent back once.

## Commands

| Command | Does |
| --- | --- |
| `redpen send FILE` | Typeset a Markdown file (`-` for standard input) and put it in the inbox. `--title` overrides the first heading. |
| `redpen wait ID` | Wait for the review, then print the images of the marked pages. `--timeout SECONDS` gives up with exit code 2. |
| `redpen show ID` | Print a document's state, and its marked pages if reviewed. |
| `redpen list` | List documents, newest first. |
| `redpen serve` | Serve the tablet's web app. `--lan` listens on your network, not only this computer; `--port` defaults to 8787. |
| `redpen link` | Print the pairing link. Takes `--lan` and `--port`, as `serve` does. |

## Where things are kept

Everything is in `~/.redpen`, or in `$REDPEN_HOME` (or `--home DIR`):

```
~/.redpen/token                   the tablet's key, readable only by you
~/.redpen/docs/<id>/source.md     what the agent sent
~/.redpen/docs/<id>/pages/1.png   the typeset pages
~/.redpen/docs/<id>/review/1.png  the pages with your ink
~/.redpen/docs/<id>/meta.json     title, state, which pages you marked
```

Delete a document's folder to remove it.

## Security

- Every page and request needs the key. Anyone who has the link has the key,
  so share it with no one.
- `redpen serve` listens only on this computer unless you add `--lan`.
- With `--lan`, traffic is plain HTTP on your local network. Use it on a
  network you trust, such as your home Wi-Fi; not on public Wi-Fi.
- Nothing is sent anywhere else. There is no account, no cloud service and no
  telemetry.

## Develop

```bash
python3 -m unittest discover -s tests -t .
```

The tests that typeset pages are skipped when Typst is not installed.

## License

[MIT](LICENSE)
