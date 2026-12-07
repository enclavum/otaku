"""What can go wrong at a provider, named — the one family a caller
catches. `str(e)` is a sentence a frontend may show as it is: it names
the provider and, where the server explained itself, carries its words.

Four kinds, by where the failure came from:

- `UnreachableError` — no server answered: a refused connection, a
  timeout, a network that is not there, a connection lost mid-stream.
- `UnauthorizedError` — the server answered that the key is missing or
  wrong (401; a 403 is the request refused, not the key), or a
  catalog that needs a key was asked without one.
- `StatusError` — the server answered with any other error status;
  `status` says which, the sentence carries its explanation, and
  `retry_after` says when the server would take the request again,
  where it said (a rate limit, an engine busy with one request).
- `DeclinedError` — the model itself answered with a refusal or an
  in-stream error frame instead of content.

Nothing of the transport crosses this line: `transport.http` maps every
failure onto these, so a caller never imports httpx.
"""


class ProviderError(Exception):
    """The base every provider failure is an instance of."""


class UnreachableError(ProviderError):
    pass


class UnauthorizedError(ProviderError):
    pass


class StatusError(ProviderError):
    """A status the server refused with. The message is the sentence a
    reader is shown, cut to fit; `detail` is the server's whole
    explanation, for a decision that must not miss a word the cut took;
    `retry_after` the seconds the server asked for before the request
    is sent again, None where it named none; `answer` the refusal's JSON
    as it came, None where it was none — for a server whose refusal says
    more than an explanation carries (ComfyUI's, by node)."""

    def __init__(
        self,
        message: str,
        status: int,
        detail: str = "",
        retry_after: float | None = None,
        answer: object = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.detail = detail
        self.retry_after = retry_after
        self.answer = answer


class DeclinedError(ProviderError):
    pass
