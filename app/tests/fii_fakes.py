"""Fakes de Firestore e helpers para testes do pipeline de FIIs (sem rede/ADC)."""

from __future__ import annotations

import io
import zipfile


class FakeFiiSnapshot:
    def __init__(self, doc_id: str, data: dict | None, exists: bool = True) -> None:
        self.id = doc_id
        self._data = data
        self.exists = exists

    def to_dict(self) -> dict | None:
        return dict(self._data) if self._data is not None else None


class FakeFiiDocRef:
    def __init__(self, client: "FakeFiiFirestoreClient", path: str) -> None:
        self._client = client
        self.path = path

    @property
    def id(self) -> str:
        return self.path.rsplit("/", 1)[-1]

    def get(self, transaction=None) -> FakeFiiSnapshot:
        data = self._client.data.get(self.path)
        return FakeFiiSnapshot(self.id, data, exists=data is not None)

    def set(self, data: dict, merge: bool = True) -> None:
        current = self._client.data.get(self.path)
        if merge and current:
            merged = dict(current)
            merged.update(data)
            self._client.data[self.path] = merged
        else:
            self._client.data[self.path] = dict(data)
        self._client.write_count += 1

    def create(self, data: dict) -> None:
        if self.path in self._client.data:
            from google.api_core.exceptions import AlreadyExists

            raise AlreadyExists("document already exists")
        self._client.data[self.path] = dict(data)
        self._client.write_count += 1


class FakeFiiQuery:
    def __init__(self, client: "FakeFiiFirestoreClient", path: str) -> None:
        self._client = client
        self._path = path
        self._filters: list[tuple[str, str, object]] = []
        self._order_field: str | None = None
        self._order_desc = False

    def where(self, field: str | None = None, op: str | None = None, value=None, *, filter=None):
        if filter is not None:
            self._filters.append((filter.field_path, filter.op_string, filter.value))
        else:
            self._filters.append((str(field), str(op), value))
        return self

    def order_by(self, field: str, direction: str = "ASCENDING"):
        if self._path in self._client.fail_order_paths:
            from google.api_core.exceptions import FailedPrecondition

            raise FailedPrecondition("índice ausente")
        self._order_field = field
        self._order_desc = direction.upper() == "DESCENDING"
        return self

    def stream(self) -> list[FakeFiiSnapshot]:
        snaps = self._client.direct_documents(self._path)
        for field, op, value in self._filters:
            if op == "==":
                snaps = [s for s in snaps if (s.to_dict() or {}).get(field) == value]
            else:
                raise AssertionError(f"Operador não suportado: {op}")
        if self._order_field:
            snaps.sort(
                key=lambda s: str((s.to_dict() or {}).get(self._order_field) or ""),
                reverse=self._order_desc,
            )
        return snaps


class FakeFiiCollection:
    def __init__(self, client: "FakeFiiFirestoreClient", path: str) -> None:
        self._client = client
        self.path = path

    def document(self, doc_id: str) -> FakeFiiDocRef:
        return FakeFiiDocRef(self._client, f"{self.path}/{doc_id}")

    def where(self, field: str | None = None, op: str | None = None, value=None, *, filter=None):
        return FakeFiiQuery(self._client, self.path).where(field, op, value, filter=filter)

    def stream(self) -> list[FakeFiiSnapshot]:
        return self._client.direct_documents(self.path)


class FakeFiiBatch:
    def __init__(self, client: "FakeFiiFirestoreClient") -> None:
        self._client = client
        self._ops: list[tuple[str, dict]] = []

    def set(self, ref: FakeFiiDocRef, data: dict, merge: bool = True) -> None:
        self._ops.append((ref.path, dict(data)))

    def commit(self) -> None:
        for path, data in self._ops:
            current = self._client.data.get(path)
            if current:
                merged = dict(current)
                merged.update(data)
                self._client.data[path] = merged
            else:
                self._client.data[path] = dict(data)
            self._client.write_count += 1
        self._ops.clear()
        self._client.commit_count += 1


class FakeFiiFirestoreClient:
    def __init__(self, data: dict[str, dict] | None = None) -> None:
        self.data: dict[str, dict] = data or {}
        self.write_count = 0
        self.commit_count = 0
        self.fail_order_paths: set[str] = set()

    def collection(self, name: str) -> FakeFiiCollection:
        return FakeFiiCollection(self, name)

    def batch(self) -> FakeFiiBatch:
        return FakeFiiBatch(self)

    def direct_documents(self, path: str) -> list[FakeFiiSnapshot]:
        prefix = f"{path}/"
        snaps: list[FakeFiiSnapshot] = []
        for key, value in self.data.items():
            if not key.startswith(prefix):
                continue
            rem = key[len(prefix):]
            if "/" in rem:
                continue
            snaps.append(FakeFiiSnapshot(rem, value))
        return snaps


def build_zip(files: dict[str, str], *, encoding: str = "latin-1") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in files.items():
            zf.writestr(name, content.encode(encoding))
    return buf.getvalue()
