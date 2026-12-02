from typing import Annotated, cast

from fastapi import Depends, Request

from hisba_ai.entrypoints.container import ServiceContainer, UseCases


def _use_cases(request: Request) -> UseCases:
    return cast(ServiceContainer, request.app.state.container).use_cases


UseCasesDep = Annotated[UseCases, Depends(_use_cases)]
