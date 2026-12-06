# Panestream

Run a coordinator, builder, and reviewer side by side in tmux. Each workstream is a tmux session on the machine running the agents. Disconnect your laptop and attach over SSH again to pick up where you left off.

## Start a workstream

On the Linux machine that will run the agents, install Python 3.8+, tmux 3.7+, and the signed-in Codex CLI. Panestream uses tmux 3.7's bracketed-paste status to check the pane before sending. Clone Panestream wherever you keep your tools.

```sh
git clone https://github.com/johworks/panestream.git
cd panestream
./panestream new feature --cwd /path/to/checkout
./panestream attach feature
```

Give the task to the coordinator in the top pane. The builder and reviewer run below it. The three roles share the checkout. The coordinator assigns work, the builder edits and tests, and the reviewer reports findings to the coordinator. The Codex launch preset sets `developer_instructions` for each pane and uses inline mode to preserve scrollback.

The default coordinator posts short updates when work changes hands, a review comes back, or progress is blocked. Each update gives enough context to rejoin the workstream after switching away. It states the goal, what's done, who has the work now, and what happens next. Status recaps and final reports also say what was verified and what still needs attention.

## Navigate the panes

The coordinator is cyan, the builder is green, and the reviewer is amber. The focused pane has a filled title. Panestream uses a separate tmux socket named `panestream` and loads your usual tmux configuration. Press your tmux prefix (`Ctrl-b` by default), release it, then press the next key.

| Key after the prefix | Action |
| --- | --- |
| Arrow keys | Focus a neighboring pane |
| `o` | Cycle through panes |
| `z` | Zoom the focused pane or restore the layout |
| `[` | Open copy mode to scroll and select text |
| `?` | Show tmux keybindings |
| `d` | Detach and leave the agents running |

With tmux mouse mode enabled, click a pane to focus it. Use `./panestream ls` to find active streams, `./panestream attach feature` to rejoin, and `./panestream stop feature` to end the session.

## Send a message

From a pane within the workstream, `panestream send reviewer 'Ready for review'` inspects the sending pane to identify the workstream and role. Use the script's full path, or put it on `PATH`. From another shell, specify the workstream.

```sh
./panestream send --stream feature coordinator 'Investigate the failing integration test.'
./panestream send --stream feature reviewer < handoff.txt
./panestream status feature
```

Panestream leaves the recipient's copy mode, pastes the sender-labeled message as a single block, and presses Enter. Existing tmux copy buffers are preserved. An active text selection is cleared when copy mode exits. `--draft` pastes without pressing Enter.

Delivery goes through the recipient's current terminal input. Send when the recipient is at its agent prompt. Use `./panestream hold --stream feature coordinator` before typing a draft or handling a dialog, then `release` when the pane is ready. `Submitted` means tmux accepted the input. The agent's handling of busy prompts and dialogs depends on its CLI. Messages rejected by Panestream can be retried. Agent sandboxes that restrict access to the tmux socket may require the CLI's normal approval flow for `send`.

## Use a different agent CLI

Set `--coordinator`, `--builder`, or `--reviewer` to a command with its arguments. The command needs to enable bracketed paste, the terminal feature that marks multiline input as a single paste. Give a custom agent its role instructions on launch or in its first prompt. Custom role commands inherit the same working directory and can call `panestream send` like the default roles.

```sh
./panestream new feature --cwd /path/to/checkout --reviewer 'claude'
```

The integration test uses a temporary tmux server and simulated agents. Run it with `python3 tests/test_panestream.py`.
