from typing import Annotated

from fastapi import Depends, Request

from app.ai.analyst import Analyst
from app.cache import Cache, get_cache
from app.marketdata.service import MarketData


def market_data(request: Request) -> MarketData:
    return request.app.state.md


def analyst(request: Request) -> Analyst:
    return request.app.state.analyst


Md = Annotated[MarketData, Depends(market_data)]
CacheDep = Annotated[Cache, Depends(get_cache)]
AnalystDep = Annotated[Analyst, Depends(analyst)]
