"""Legacy-compatible memory API backed by the account transactional database."""
from ..runtime_paths import DATA_DIR
from .core_store import CoreStore

def path_for(memory_type, storage_tier):
    """Legacy migration path; no longer the live source of truth."""
    return DATA_DIR / f"memories.{memory_type}.{storage_tier}.jsonl"

class JsonlStore:
    @staticmethod
    def read(memory_type, storage_tier):
        from ..memory.schema import MemoryItem
        return [MemoryItem.model_validate(row) for row in CoreStore(DATA_DIR).read(f"{memory_type}.{storage_tier}")]

    @staticmethod
    def write_all(memory_type, storage_tier, items):
        CoreStore(DATA_DIR).replace(f"{memory_type}.{storage_tier}", [item.model_dump(mode="json") for item in items])
