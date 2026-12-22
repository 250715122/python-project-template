"""分页参数、排序白名单与统一分页响应。"""

from typing import Annotated

from fastapi import Depends
from fastapi import Query
from pydantic import BaseModel
from pydantic import Field

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100


class PageParams(BaseModel):
    """分页参数。

    Attributes:
        page: 页码，从 1 开始。
        page_size: 每页条数，上限 ``MAX_PAGE_SIZE``。
    """

    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE)

    @property
    def offset(self) -> int:
        """当前页的起始偏移。"""
        return (self.page - 1) * self.page_size


def get_page_params(
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[
        int, Query(ge=1, le=MAX_PAGE_SIZE)
    ] = DEFAULT_PAGE_SIZE,
) -> PageParams:
    """从查询串解析分页参数。"""
    return PageParams(page=page, page_size=page_size)


Pagination = Annotated[PageParams, Depends(get_page_params)]


class Page[T](BaseModel):
    """统一分页响应体，作为 ``Resp`` 的 ``data``。

    Attributes:
        items: 当前页数据。
        total: 满足条件的总条数。
        page: 当前页码。
        page_size: 每页条数。
    """

    items: list[T]
    total: int
    page: int
    page_size: int
