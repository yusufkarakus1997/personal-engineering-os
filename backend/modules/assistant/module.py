from ...core.registry import ModuleSpec
from .router import router
from .spec import ENTITIES, MIGRATIONS

MODULE = ModuleSpec(
    name="assistant", title="AI asistan", version="2.0.0", migrations=MIGRATIONS, entities=ENTITIES, router=router,
    description="Bağlam seçimli, erişilen verileri gösteren, izinli deterministik araçlar kullanan yerel asistan.")
