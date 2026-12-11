# Relate hackathon submission checklist

Use this checklist for the owner’s public handoff. Official rules reviewed on December 11, 2026. [Official rules](https://relate.devpost.com/rules) · [Hackathon overview](https://relate.devpost.com/)

## Repository and verification

- [x] Provide installation, runnable CLI and workspace commands, model configuration, provenance, and store location. [README](../README.md)
- [x] Include the inspectable Relate directory at `storage/submission-store/`, along with the synthetic sources and acceptance fixtures. [Inspect the included store](../README.md#inspect-the-included-relate-directory)
- [x] Record executed checks and any open P0 acceptance gate. [Implementation status](implementation-status.md)
- [x] Prepare a runnable CLI rehearsal and a storyboard under two minutes. [Demo script](../scripts/demo.py) · [Recording storyboard](demo.md)
- [x] Verify a live SMS consolidation assessment with a configured model and persist its grounded result. [Implementation status](implementation-status.md)
- [ ] Review the files and account for AI-assisted implementation and third-party dependencies in the submission. Runtime dependencies are Relate, Pydantic, and Streamlit. The dev dependency is pytest. Describe the provider and model used in the recording.
- [ ] Choose a repository license and publish the repository on GitHub with topic `relate`. Before publication, check the working tree and Git history for credentials, local stores, and private artifacts. [Official rules](https://relate.devpost.com/rules)

## Recording and entry

- [ ] Rehearse with the recording account’s provider key, then record up to two minutes of the running project. Show real Relate-backed results, the configured model mode, CH001, and historical evidence. Review the recording for secrets and confirm it can be viewed without a login or payment. [Official rules](https://relate.devpost.com/rules)
- [ ] Provide the project description, repository, instructions for judges to use their own provider credentials, and demo link through the Devpost entry. Recheck eligibility and the deadline before submitting. [Hackathon overview](https://relate.devpost.com/) · [Official rules](https://relate.devpost.com/rules)

Suggested description. GraphMind is a local enterprise application intelligence agent. It queries a persistent Relate graph to trace outage impact, evaluate consolidation and retirement, and explain deterministic decisions with source evidence and snapshot history. The demo uses fictional enterprise metadata and a controlled integration remap.
