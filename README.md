# Groq Self-Extending Agent

A small command-line agent that starts without task-specific tools. Its bootstrap capability is creating a new, persistent Python tool for whatever task is requested, then calling that tool. Later runs can reuse generated tools.

Generated tools can import installed Python modules to handle different tasks; copying is one example, not a fixed capability list. The runner blocks shell/subprocess and selected system modules. The provided `copy_file` helper is available for guarded copies. Generated tools can otherwise perform the actions supported by the Python modules they import, so inspect new tool files before reuse.

## Setup (PowerShell)

```powershell
cd C:\Users\zaina\Projects\groq-file-agent
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m playwright install chromium
$env:GROQ_API_KEY = "your Groq API key"
```

Get a key from the Groq console and set it in your shell. The agent reads `GROQ_API_KEY`; it does not contain or reuse credentials from another project. Optionally set `GROQ_MODEL` to a model enabled for your account; default is `openai/gpt-oss-120b`.

## Example

Quote the whole task, especially when the folder path contains spaces:

```powershell
python .\src\agent.py "List the names and extensions of files in C:\Users\zaina\Documents\sample folder"
```

On its first run for a new capability, the model defines a Python function, the agent checks its imports and structure, saves it under `tools\`, then executes it. Subsequent runs can reuse it. Local absolute paths are replaced with aliases before requests reach the model and restored only for local execution.

For example, ask it to copy files from one explicitly named folder into another. It can also create new tools for other requested tasks. Review generated code before reuse; generated tools can perform the kinds of actions available through their imported Python libraries.

## Filling forms

The reusable `fill_html_form` tool can open a visible Chromium window at a URL or attach to the focused tab in a Chrome window started with remote debugging. It inspects the page's current HTML controls each time it runs. It matches labels, names, IDs, and placeholders against your local JSON profile, fills supported text/select/checkbox/radio fields, and attaches only files you explicitly map in the profile. The generator page creates a fresh random form when opened; `CURRENT_TAB` instead works with the form already displayed in the debugging-enabled Chrome window.

Copy `form_profile.example.json` to `form_profile.json`, then edit the `fields` and `files` values. Keep private information in the ignored `form_profile.json`; it is not sent to Groq. On non-local websites the tool shows the host and planned field/file names and asks you to type `YES` before filling. It never submits the form. Review the open page and submit it yourself if appropriate; passwords, CAPTCHA, and agreement/consent/confirmation fields are left for manual review.

```powershell
Copy-Item .\form_profile.example.json .\form_profile.json
# Edit .\form_profile.json, then:
python .\src\agent.py 'Fill http://127.0.0.1:5500/form-generator.html using C:\Users\zaina\Projects\groq-file-agent\form_profile.json'
```

To fill the page already open in Chrome, start a separate Chrome window with a dedicated profile and local debugging port. Chrome 136+ requires a non-default user-data directory for remote debugging; do not point this at your everyday Chrome profile. In a second PowerShell window, open the form in that Chrome window, then tell the agent to fill the currently open tab:

```powershell
$chrome = "$env:ProgramFiles\Google\Chrome\Application\chrome.exe"
if (-not (Test-Path $chrome)) { $chrome = "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe" }
Start-Process -FilePath $chrome -ArgumentList '--remote-debugging-port=9222', '--user-data-dir=C:\Users\zaina\Projects\groq-file-agent\chrome-agent-profile'
```

In the agent's PowerShell window:

```powershell
python .\src\agent.py 'Fill the form in my currently open browser tab using C:\Users\zaina\Projects\groq-file-agent\form_profile.json'
```

The agent attaches to the focused tab and leaves that Chrome window open when it disconnects. If you already have ordinary Chrome open, this starts a separate window/profile; it does not attach to the regular Chrome session.

The same debugging-enabled Chrome can be used to open pages such as Naukri Recommended Jobs:

```powershell
python .\src\agent.py 'Open Naukri recommended jobs in my current browser'
```

The agent navigates to `https://www.naukri.com/mnjuser/recommendedjobs`. Sign in to Naukri yourself in the dedicated Chrome profile first if needed. The navigation tool only opens the page; it does not apply to jobs or change your profile.

Install Playwright's browser binary once with `python -m playwright install chromium` after installing requirements. To use an existing Python installation if `py` or `python` is not on PATH, invoke its full executable path when creating the venv, then use `.venv\Scripts\python.exe` for the remaining commands. For example, this machine has previously used `C:\Users\zaina\Projects\clashbot\.venv\Scripts\python.exe` as that bootstrap interpreter.

Generated tools are plain Python files you can inspect or remove. Their metadata is stored in `tools\manifest.json`. Do not add sensitive file contents to an agent request. This project is a learning prototype, not a hardened sandbox for running untrusted generated code.
