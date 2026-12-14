from fastapi import Query, Response
from sqlalchemy.orm import Query as DatabaseQuery


class Pagination:
    def __init__(self, response: Response, limit: int = Query(50, ge=1, le=100),
                 offset: int = Query(0, ge=0, le=2147483647)):
        self.response = response
        self.limit = limit
        self.offset = offset

    def fetch(self, query: DatabaseQuery):
        self.response.headers["X-Total-Count"] = str(query.order_by(None).count())
        return query.offset(self.offset).limit(self.limit).all()
