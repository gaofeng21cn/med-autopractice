<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/branding/medautopractice-logo-dark.webp" />
    <source media="(prefers-color-scheme: light)" srcset="assets/branding/medautopractice-logo.webp" />
    <img src="assets/branding/medautopractice-logo.webp" alt="Med Auto Practice logo" width="132" decoding="async" />
  </picture>
</p>

<p align="center"><strong>English</strong> | <a href="./README.md">中文</a></p>

<h1 align="center">Med Auto Practice</h1>

Med Auto Practice (MAP) is an open-source clinical work agent for physicians. After rounds, you can ask MAP to draft progress notes, prepare order changes, and organize structured records and disease cohorts as you would ask a colleague. You can organize text records locally or try the built-in visual inpatient workstation without connecting to a hospital network. Once an authorized system has passed site qualification, a physician reviews and approves every proposed write, and MAP independently reads it back from the original system after execution.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/branding/medautopractice-overview-dark.webp" />
    <source media="(prefers-color-scheme: light)" srcset="assets/branding/medautopractice-overview.webp" />
    <img src="assets/branding/medautopractice-overview.webp" alt="The MAP workflow from a clinician's request through record collection, drafting and review to entry in the hospital system and verification of the result" width="100%" decoding="async" loading="lazy" />
  </picture>
</p>

## Three-layer architecture

| Layer | Responsibility |
| --- | --- |
| **Top · Clinical workflows and review** | Draft progress notes, propose order additions, changes, and discontinuations, check for changes in the clinical facts, and clean records into structured data and long-format research tables. Generate a clinical review card before writing and reopen the original system afterward to reconcile what was saved. |
| **Middle · No-code recording and site adaptation** | Use the built-in synthetic inpatient workstation and four templates for common clinical interfaces. After a person demonstrates the steps, the import tools automatically strip recognizable patient identifiers and compile the steps into a declarative Playbook outside the repository. |
| **Bottom · Direct on-site access or off-site KVM** | Connect from an authorized on-site workstation through Windows UIA, browser CDP, or FHIR. When software cannot be installed on the target workstation, use an authorized off-site channel to operate its display, keyboard, and mouse with zero software on the target. The open-source bridge supports GLKVM, PiKVM, JetKVM, NanoKVM, TinyPilot, and standard VNC virtual machines. [KVM Bridge](https://github.com/gaofeng21cn/kvm-bridge) |

## How the work continues after rounds

After rounds, hand MAP your observations, assessment, and plan for the day. In an authorized, qualified environment, it works within the same encounter to find relevant labs, nursing notes, and prior records. It proceeds when the information is sufficient and brings you any changes or missing details that could affect the result.

When reviewing a progress note, you can check when the key findings were recorded and where they came from. When reviewing orders, you see the proposed additions, changes, and discontinuations with their rationale. Once you confirm the changes, MAP enters them and reopens the original system to check what was saved. You make the clinical decisions and sign the records.

The work can span more than one session. When you return to a batch of orders, MAP brings back the draft, the evidence, and the current progress from the same task. It checks any new results that affect the proposal. If entry was interrupted, it checks what the original system saved before continuing.

## Give MAP a task

> “Write today's progress note using my notes from rounds, last night's nursing notes, and the latest results. Let me review it first, then save the approved note in the chart.”

> “Prepare the orders for the treatment plan we just agreed on. Show me what you'd add, change, or discontinue. Once I confirm, enter the orders and check what the system saved.”

> “Organize this disease cohort using the agreed inclusion criteria. Summarize each patient's latest results and list who is due for follow-up and what still needs checking.”

## Get started

### 1. Guided setup in conversation (OPL Software Center or an MCP client)

Install **Med Auto Practice** from OPL Software Center or load the MAP server in your MCP client. Open a new conversation and start with what you have. The wizard can initialize a demo site or guide you through connecting a test system.

> Organize the text records I have and flag conflicts and missing details.

> Walk me through rounds, drafting a progress note, and reviewing orders in the simulated inpatient workstation.

> Use the setup wizard to help me connect to an authorized test system and calibrate read-only access first.

### 2. Try the simulated inpatient workstation from source (Git and Python 3.10+)

The simulator uses only the Python standard library. Select the sandbox in the setup wizard, or press Enter to accept it as the default.

```bash
git clone https://github.com/gaofeng21cn/med-autopractice.git
cd med-autopractice
python3 scripts/map_init.py
python3 scripts/run_sandbox_his.py --open-browser
```

Use `python3 scripts/map_init.py --tier sandbox` to skip the prompt. The browser shows synthetic records, test results, and drafts. To run the full simulated approval and independent readback in one command, open another terminal in the checkout and run:

```bash
python3 scripts/map_demo.py
```

### 3. Connect a test environment and record a demonstration

In an authorized test environment, choose local UIA, browser CDP, or KVM Bridge and calibrate read-only access first. Enable teaching capture and demonstrate the steps on screen. Use `map_import_recorded_steps` or `scripts/site_recorder.py` to convert the captured events into a de-identified Playbook stored in a private local configuration directory outside the repository.

Use `scripts/site_qualify.py` to verify site operations. Until long-text KVM entry passes qualification, the system stays in `draft_only` mode and delivers reviewable drafts. [KVM Bridge](https://github.com/gaofeng21cn/kvm-bridge) · [Site survey and qualification](docs/site-survey.md)

## Privacy & safety boundaries

- The public repository uses synthetic patient, encounter, and demo data such as `SYNTH-*`. Site configuration, Playbooks, and the encrypted task store live in private local directories outside the repository.
- Cross-device control uses local OCR by default and sends only text and coordinates to the model context (`ocr_only`). This mode blocks outbound raw full-screen captures.
- A physician approves each proposed change against its proposal digest and clinical facts revision. MAP independently reads back the result from the original system for physician acceptance. Physicians make clinical decisions and formally sign records.

## Documentation and contributing

[Installation and setup](docs/getting-started.md) · [Architecture](docs/architecture.md) · [System integration and development](docs/hospital-adapters.md) · [Site survey and qualification](docs/site-survey.md)

[Implementation and acceptance](docs/roadmap.md) · [Documentation index](docs/README.md) · [Contributing](CONTRIBUTING.md) · [Apache-2.0 license](LICENSE)
