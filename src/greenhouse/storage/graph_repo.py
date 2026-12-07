from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from greenhouse.config import CONFIG
from greenhouse.domain.graph_ops import default_graph
from greenhouse.domain.models import GreenhouseGraph


class GraphRepository:

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or CONFIG.paths.graph_path
        self._cached_mtime_ns: int | None = None
        self._cached_graph: GreenhouseGraph | None = None

    def load(self) -> GreenhouseGraph:
        if not self.path.exists():
            return default_graph()

        with self.path.open('r', encoding='utf-8') as f:
            raw = json.load(f)

        graph = GreenhouseGraph.from_dict(raw)
        self._cached_mtime_ns = self.path.stat().st_mtime_ns
        self._cached_graph = graph
        return graph

    def load_if_changed(self) -> GreenhouseGraph:
        if not self.path.exists():
            return default_graph()

        current_mtime_ns = self.path.stat().st_mtime_ns
        if self._cached_graph is not None and self._cached_mtime_ns == current_mtime_ns:
            return self._cached_graph

        return self.load()

    def save(self, graph: GreenhouseGraph) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(graph.to_dict(), indent=2, ensure_ascii=False)

        fd, tmp_name = tempfile.mkstemp(
            dir=str(self.path.parent),
            prefix=f'.{self.path.stem}_',
            suffix='.tmp',
        )
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as tmp_file:
                tmp_file.write(payload)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            os.replace(tmp_path, self.path)
        except Exception:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise

        self._cached_mtime_ns = self.path.stat().st_mtime_ns
        self._cached_graph = graph
