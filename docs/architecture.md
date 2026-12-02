# Architecture – SmartBudget Factory

```mermaid
flowchart TD
    User[Human Developer]
    GitHub[GitHub Issues and Pull Requests]
    N8N[n8n Orchestrator]
    Ollama[Ollama AI Model]
    Runner[Python Flask Runner]
    Codex[Codex CLI]
    App[SmartBudget Application]

    User -->|Create and approve tasks| GitHub
    GitHub <-->|Issues, labels and comments| N8N
    N8N <-->|Refine specification| Ollama
    N8N -->|Send approved task via HTTP| Runner
    Runner -->|Start coding agent| Codex
    Codex -->|Implement and test| App
    Runner -->|Push branch| GitHub
    N8N <-->|Poll task results| Runner
    N8N -->|Create pull request| GitHub
    GitHub -->|Review pull request| User
```