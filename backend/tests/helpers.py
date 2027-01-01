from copy import deepcopy
from types import SimpleNamespace


class MemoryQuery:
    def __init__(self, database, table):
        self.database = database
        self.table_name = table
        self.action = "select"
        self.values = None
        self.filters = []
        self.single = False

    def select(self, *_columns):
        self.action = "select"
        return self

    def insert(self, values):
        self.action = "insert"
        self.values = values
        return self

    def update(self, values):
        self.action = "update"
        self.values = values
        return self

    def delete(self):
        self.action = "delete"
        return self

    def eq(self, column, value):
        self.filters.append((column, value))
        return self

    def limit(self, _limit):
        return self

    def order(self, *_args, **_kwargs):
        return self

    def maybe_single(self):
        self.single = True
        return self

    def execute(self):
        rows = self.database.tables.setdefault(self.table_name, [])
        if self.action == "insert":
            inserted = deepcopy(self.values)
            rows.append(inserted)
            result = [inserted]
        else:
            matched = [row for row in rows if all(row.get(k) == v for k, v in self.filters)]
            if self.action == "select":
                result = matched
            elif self.action == "update":
                for row in matched:
                    row.update(deepcopy(self.values))
                result = matched
            else:
                for row in matched:
                    rows.remove(row)
                result = matched
        if self.single:
            result = result[0] if result else None
        return SimpleNamespace(data=result)


class MemoryDatabase:
    def __init__(self, tables=None):
        self.tables = tables or {}

    def table(self, name):
        return MemoryQuery(self, name)
