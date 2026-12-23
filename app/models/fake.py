from typing import Callable, Iterable

from app.models.base import LanguageModel, ModelRequest, ModelResponse
from app.models.errors import ModelError

FakeReply = str | ModelError


class FakeModel(LanguageModel):
    """Scripted model for tests. It never touches the network.

    Pass a sequence of replies to play back in order, or a function that
    computes one from the request. A ModelError reply is raised.
    """

    def __init__(
        self,
        replies: Iterable[FakeReply] | Callable[[ModelRequest], FakeReply],
    ):
        if callable(replies):
            self._reply = replies
        else:
            script = iter(list(replies))
            self._reply = lambda request: next(
                script, ModelError("FakeModel has no replies left")
            )
        self.requests: list[ModelRequest] = []
        # Reported as the model that answered.
        self.name = "fake"

    def generate(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        reply = self._reply(request)
        if isinstance(reply, ModelError):
            raise reply
        return ModelResponse(
            text=reply,
            model=self.name,
            usage={"input_tokens": 1, "output_tokens": 1},
        )
