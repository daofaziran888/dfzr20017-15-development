"""Durable module records; a write transaction holds its snapshot through validation."""

from contextlib import closing, contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import sqlite3

from app.seed import SEED_ROWS


class Store:
    def __init__(self):
        self.path = Path(os.environ.get("WORKBENCH_DB", "runtime/workbench.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.active = ContextVar("workbench_transaction", default=None)
        with closing(self.connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)"
            )
            db.executemany(
                "INSERT OR IGNORE INTO modules VALUES (?,?)",
                [
                    (name, json.dumps(rows, ensure_ascii=False))
                    for name, rows in SEED_ROWS.items()
                ],
            )

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    @staticmethod
    def _upsert_records(db, module, records):
        db.execute(
            "INSERT INTO modules (name, records) VALUES (?,?) "
            "ON CONFLICT(name) DO UPDATE SET records=excluded.records",
            (module, json.dumps(records, ensure_ascii=False)),
        )

    @contextmanager
    def edit(self, module):
        """单模块写事务：事务内 ``store.rows(module)`` 返回同一份可变快照。"""
        with self.edit_modules(module) as records_by_module:
            yield records_by_module[module]

    @contextmanager
    def edit_modules(self, *modules):
        """跨模块写事务：所有模块的快照在同一连接/事务内读取并一次性提交。

        合作交割清单需要在一个事务里同时更新交割清单聚合与知识产权登记，
        因此提供多模块快照；任一环节抛错时整体回滚，保证“分件失败从原清单恢复”。
        """
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            records_by_module = {module: self.read(db, module) for module in modules}
            token = self.active.set({"db": db, "records": records_by_module})
            try:
                yield records_by_module
            except Exception:
                db.rollback()
                raise
            else:
                for module, records in records_by_module.items():
                    self._upsert_records(db, module, records)
            finally:
                self.active.reset(token)

    @staticmethod
    def read(db, module):
        row = db.execute(
            "SELECT records FROM modules WHERE name=?", (module,)
        ).fetchone()
        return json.loads(row[0]) if row else []

    def module_names(self):
        return sorted(SEED_ROWS)

    def rows(self, module):
        active = self.active.get()
        if active is not None:
            records = active.get("records", {})
            if module in records:
                return records[module]
            return self.read(active["db"], module)
        with closing(self.connect()) as db:
            return self.read(db, module)

    def find(self, module, entry_id):
        return next((row for row in self.rows(module) if row["id"] == entry_id), None)

    def overview(self):
        with closing(self.connect()) as db:
            modules = []
            for key, encoded in db.execute(
                "SELECT name, records FROM modules ORDER BY name"
            ):
                rows = json.loads(encoded)
                modules.append(
                    dict(
                        name=key,
                        created=len(rows),
                        pending=sum(bool(r.get("pending")) for r in rows),
                        abnormal=sum(bool(r.get("abnormal")) for r in rows),
                    )
                )
        cards = [{"label": "业务模块", "value": len(modules)}]
        for field, label in [
            ("created", "记录总数"),
            ("pending", "待处理"),
            ("abnormal", "异常量"),
        ]:
            cards.append({"label": label, "value": sum(row[field] for row in modules)})
        return {"cards": cards, "modules": modules}


store = Store()
