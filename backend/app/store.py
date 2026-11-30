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
        # 路径延迟解析：测试与部署可能在导入后才指定 WORKBENCH_DB。
        self._path: Path | None = None
        self.active = ContextVar("workbench_transaction", default=None)

    @property
    def path(self) -> Path:
        if self._path is None:
            self._path = Path(os.environ.get("WORKBENCH_DB", "runtime/workbench.sqlite3"))
            self._path.parent.mkdir(parents=True, exist_ok=True)
        return self._path

    def reset_path(self) -> None:
        """放弃已缓存的库路径，下次访问按当前 WORKBENCH_DB 重新解析（测试隔离用）。"""
        self._path = None

    def _ensure_schema(self):
        # 每次连接都执行：语句本身幂等，且测试会切换到新的库文件，不能只初始化一次。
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

    @contextmanager
    def edit(self, module):
        with self.edit_many(module) as snapshots:
            yield snapshots[module]

    @contextmanager
    def edit_many(self, *modules):
        """一次事务内读写多个模块；yield 时返回各模块记录副本，退出时统一落库。

        业务规则要求赤潮上报同时改动赤潮记录、证据和营养盐样品，
        因此跨模块校验与写入必须共用同一事务与同一份内存快照。
        """
        with closing(self.connect()) as db, db:
            self._ensure_schema()
            db.execute("BEGIN IMMEDIATE")
            snapshots = {module: self.read(db, module) for module in modules}
            token = self.active.set((db, modules[0], snapshots))
            try:
                yield snapshots
                db.executemany(
                    "INSERT INTO modules(name, records) VALUES(?,?) "
                    "ON CONFLICT(name) DO UPDATE SET records=excluded.records",
                    [
                        (module, json.dumps(records, ensure_ascii=False))
                        for module, records in snapshots.items()
                    ],
                )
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
        if active:
            db, current, records = active
            if isinstance(records, dict):
                if module in records:
                    return records[module]
            elif module == current:
                return records
            return self.read(db, module)
        with closing(self.connect()) as db:
            self._ensure_schema()
            return self.read(db, module)

    def find(self, module, entry_id):
        return next((row for row in self.rows(module) if row["id"] == entry_id), None)

    def overview(self):
        with closing(self.connect()) as db:
            self._ensure_schema()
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
