# PROCESS_LOG.md

## AI tools used

- **Claude Code (Harness / CLI)**
- **Cursor IDE**
- **NVIDIA NIM API** - nemotron-3.5-super-vl-120b-a12b
- Models: **Opus 5.5**, **Sonnet 5.5**

## Development narrative

When developing a new project I always like to start at the planning and brainstorming phase. I began by researching ideas and projects with GPT, then defining an agent handoff document as markdown to continue the process of building. I utilize Claude Code within Cursor IDE and start off with plan mode on Opus 5.5, initialize the README.md, AGENTS.md, and recently discovered the idea of a REVIEW.md as well. I orchastrate multiple agents in sonnent to build features and different parts of the application such as the API, frontend, tests, and more. 

Although there were still parts that required the human in the loop component such as the google cloud project configuration which the agent setup but I needed to verify along with the creation of the API keys. Initially I wanted to setup some authentication and login for my application but decided not to because of the complexity that came with it. 

## AI-generated code attribution

Claude Code generated most of the code and documentation under my direction:

| Area | Files | My role |
|---|---|---|
| Backend, agent, guardrails | `api/app/**`
| Tests, eval harness | `api/tests/**`, `api/evals/**` |
| Frontend | `web/src/**` |
| Fixtures, CI, deployment | `fixtures/`, `.github/`, `deploy/cloudrun/**` |

My input was primarily in terms of the architecture design, what tools and tech stack the application will be built with, what tests do we need to define and add, CI, and CD with Google Cloud Run (serverless).

## Verification narrative

In an agentic era there are various ways to test and verify your application and it's code. This includes a wide range of actions such as testing for code coverage, having an independent code review agent review your code, defining agent loops that keep going until it reaches a specific goal. Then there's e2e, unit, integration, lint tests that one can setup within a CI pipeline to ensure there's a safe build/artifact and code meets the test suites defined. 

Throughout my development process I utilized Claude Code to run a series of automated tests (about 60), setup four prompt injection attacks, and ran evaluations on the real model. Eventually I came to find out that the real model exposed a bug the tests had missed: clean invoices were escalated because an unneeded approval check "failed". It was fixed and given a regression test. In addition, I made sure to test the application both locally with localhost and with the live site that is deployed. I setup files and ran the evaluations or applications against those files or so called cases. 

Another method I enjoy in terms of testing and verifying my application is using a series of verification skills such as the /code-review, and many other code review and security review skills. 

## What I learned

This project allowed me to learn and revisit some common topics such as HITL, Agent A2A and more. I enjoyed the creative aspect and flexible to choose and define your own project. By having this flexibility I was able to learn more about various other topics that I normally wouldn't have explored. 

I explored and learned about topics such as multi-step planning with self correction, agentic RAG, human in the loop approval which applies to the human approves the cases or end output. In addition came various other technologies such as SQLite, nginx, proxy and more. 
