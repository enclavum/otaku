"""The OpenAI protocol as a client (`client.OpenAIClient`): its listing
(`models`), its completion half (`completion`, a thinking level spelled
on the fields an engine reads among it) — a request written
(`requests`), an answer's frames read (`frames`) — and its dictation
half (`dictation`). Every engine in `clients/` that speaks it subclasses
`OpenAIClient` and, where it has something of its own to say, the
halves.
"""
