# redpen

**Review your agents' plans with a pen, on any of your machines.**

Your agent, on any machine in your [Open Machine](https://openmachine.app)
network, writes a plan and sends it to your iPad. You read it like paper:
circle, strike, scribble a question in the margin, tap **Done**. The agent, on
that machine, reads your marks and carries on.

<p align="center">
  <img src="docs/ipad-review.png" width="560" alt="A plan on an iPad, with a word circled, an arrow to “cron?” in the margin, and a step struck out with “NO”.">
</p>

## Just Open Machine

Pen review of agent work usually means building a small cloud: a hosted
worker to hold the documents, a synced folder to move the pages, and a model
API to read the handwriting. redpen needs none of that.

| You need | Usual setup | redpen |
| --- | --- | --- |
| A way between the agent's machine and the tablet | A hosted worker and a synced folder | Open Machine, which already connects your machines |
| Someone to read your handwriting | An OCR model API, with its own key and bill | Your agent, which reads the page images itself |
| An app on the tablet | A device app or sync client | Safari |
| Accounts and keys to manage | One per service | None beyond Open Machine |

Nothing leaves your machines. The agent you already use, on the machine where
it already works, gets your review.

## How it works

```
  gpu-box.om                       your Mac (the hub)               iPad
 ┌──────────────────────┐        ┌─────────────────────┐        ┌──────────┐
 │ agent                │ Open   │ redpen serve        │ Wi-Fi  │ Safari   │
 │  redpen send plan.md ├────────▶  typesets the pages ├────────▶ you write│
 │  redpen wait <id>    ◀────────┤  keeps the inbox    ◀────────┤ tap Done │
 └──────────────────────┘ Machine└─────────────────────┘        └──────────┘
```

1. On any machine, the agent runs `redpen send plan.md`. It needs only
   Python: no Typst, no network setup, no open port.
2. On your Mac, `redpen serve --machine gpu-box.om` keeps one Open Machine SSH
   session to each machine you name. It collects their documents, typesets
   them with a wide margin to write in, and puts them in the tablet's inbox,
   labelled with the machine they came from.
3. **Done** sends each page back as an image with your ink on it, over the
   same session, to the machine that sent it.
4. `redpen wait` returns there with the images of the pages you marked. The
   agent reads them and answers.

The hub always connects out to the machines; a machine never connects to the
hub. Each session is an ordinary Open Machine session, so it runs at that
machine's access level and under its rules.

This is what the agent gets back:

<p align="center">
  <img src="docs/agent-sees.png" width="420" alt="The same page as a flat image, with the red marks on it.">
</p>

## Set up

You need [Open Machine](https://openmachine.app) on your Mac and on the
machines your agents run on, Python 3.10 or later on each, and a tablet or
phone on the same Wi-Fi as your Mac.

### 1. Install redpen on each agent machine

```bash
ssh gpu-box.om 'curl -fsSL https://raw.githubusercontent.com/LuozhuZhang/redpen/main/install.sh | sh'
```

It installs one file, `~/.local/bin/redpen`. redpen keeps that machine's
documents in `~/.redpen`, so its access level must let it write there.

### 2. Install redpen and Typst on your Mac

```bash
curl -fsSL https://raw.githubusercontent.com/LuozhuZhang/redpen/main/install.sh | sh
brew install typst
```

Only the hub typesets, so only the hub needs [Typst](https://typst.app). The
first document downloads one Typst package,
[cmarker](https://typst.app/universe/package/cmarker); after that, typesetting
works offline.

### 3. Start the hub and pair the tablet

```bash
redpen serve --lan --machine gpu-box.om --machine build-box.om
```

```
redpen 0.2.0 is serving /Users/you/.redpen
Open this link on your tablet (it carries your key; keep it private):
  http://192.168.1.20:8787/?key=…
Collecting documents over Open Machine from: gpu-box.om, build-box.om
Press Ctrl-C to stop.
19:25:36  gpu-box: connected (redpen 0.2.0).
19:25:36  build-box: connected (redpen 0.2.0).
```

Open the link on the iPad once. Safari keeps the key, so from then on
`http://192.168.1.20:8787` is enough; add it to your Favorites. Lost the link?
`redpen link --lan` prints it again.

A machine that is off or unreachable is retried until it comes back; the hub
prints why it could not connect.

### 4. Teach your agent

For Claude Code, copy the skill to each agent machine:

```bash
ssh gpu-box.om 'mkdir -p ~/.claude/skills/redpen && curl -fsSL https://raw.githubusercontent.com/LuozhuZhang/redpen/main/skills/redpen/SKILL.md -o ~/.claude/skills/redpen/SKILL.md'
```

For another agent, point it at [skills/redpen/SKILL.md](skills/redpen/SKILL.md);
it is plain instructions.

## Use it

Ask your agent, on any of those machines:

> Write a plan for moving the nightly eval to the GPU box, and redpen it
> before you start.

It runs `redpen send`, tells you the plan is on the tablet, and waits. When
you tap **Done**, it reads your marks, tells you how it read each one, and
goes on.

By hand:

```bash
redpen send plan.md                  # prints an ID
redpen wait 20261130-192548-957cc3   # returns when you tap Done
```

`redpen send` also works on the hub itself, for an agent running on your Mac.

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
| `redpen send FILE` | Put a Markdown file (`-` for standard input) in the tablet's inbox. `--title` overrides the first heading. |
| `redpen wait ID` | Wait for the review, then print the images of the marked pages. `--timeout SECONDS` gives up with exit code 2. |
| `redpen show ID` | Print a document's state, and its marked pages if reviewed. |
| `redpen list` | List documents, newest first. |
| `redpen serve` | Run the hub. `--machine HOST` collects documents from an Open Machine host (repeat it for more); `--lan` lets the tablet connect; `--port` defaults to 8787. |
| `redpen link` | Print the pairing link. Takes `--lan` and `--port`, as `serve` does. |

A document is **waiting for a hub** until a hub typesets it, then **on the
tablet**, then **reviewed**. If the hub cannot typeset it, it is **failed**,
and `redpen wait` says why.

## Where things are kept

On each machine, in `~/.redpen` (or `$REDPEN_HOME`, or `--home DIR`):

```
~/.redpen/docs/<id>/source.md     what the agent sent
~/.redpen/docs/<id>/review/1.png  the pages with your ink
~/.redpen/docs/<id>/meta.json     title, state, which pages you marked
```

The hub also keeps the typeset pages (`pages/1.png`), a copy of each
machine's documents, and the tablet's key (`token`, readable only by you).
Delete a document's folder to remove it.

## Security

- Between your machines, everything travels in Open Machine sessions that the
  hub opens. No machine listens on a port for redpen.
- The tablet needs the key for every page and request. Anyone who has the link
  has the key, so share it with no one.
- `redpen serve` listens only on your Mac unless you add `--lan`. With
  `--lan`, the tablet's traffic is plain HTTP on your local network: use it on
  a network you trust, such as your home Wi-Fi, not on public Wi-Fi.
- There is no account, no cloud service and no telemetry.

## Develop

```bash
python3 -m unittest discover -s tests -t .
./scripts/build.sh   # builds dist/redpen, the single file install.sh fetches
```

The tests that typeset pages are skipped when Typst is not installed.

## License

[MIT](LICENSE)
