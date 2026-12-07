"""The System One protocol as a client: `decision`, the half that puts
typed questions to a decision model and reads its probabilities. Not
OpenAI's protocol, but served beside it — the same server, the same key,
the same model listing — so the half is handed the client's transport,
and every engine in `clients/` that serves it names it as its
`decision_class`; the others have none.
"""
