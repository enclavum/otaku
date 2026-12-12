"""The background agents, and how their parts meet:

- The orchestrator (`AgentOrchestrator`) decides which agents should
  act on a story event, creates a job for each (`AgentJob`), and submits
  it to the runner (`AgentRunner`), which returns the job's future
  (`AgentJobFuture`).
- The runner gives each job, in turn, to its agent (`Agent`) with a
  context (`AgentRunContext`); the agent runs it and returns a result
  (`AgentJobResult`).
- An agent whose job is a story completion asks its model through
  `AgentStoryCompletion`, reading the story whole or short
  (`AgentContextMode`).
- The runner sets the result on the job's future.
- The future calls the orchestrator back, which decides from the
  result whether another agent should act, and if so submits its job.
- A user call (`AgentRunner.give_way`) stops an agent's job on
  its engine, and the runner puts it back.
- The frontends read each agent's status (`AgentStatus`) in the app's
  status (`AppStatus`).
"""
