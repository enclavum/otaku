"""What every background agent is to the runner (`agents.runner`): the
agent itself and how the runner treats its jobs (`agent`), what any
agent's job is to the runner, its future and what a run gives back
(`job`), and what one run is handed (`run`). A new agent is a subclass
and a registration; the runner names none, and no agent names another's
job: what follows an end is the backend's (`backend.story.agents`)."""
