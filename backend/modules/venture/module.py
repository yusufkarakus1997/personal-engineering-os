from ...core.registry import ModuleSpec
from .router import router
from .spec import ENTITIES, MIGRATIONS

MODULE = ModuleSpec(
    name="venture", title="Girişimcilik", version="1.8.0", migrations=MIGRATIONS, entities=ENTITIES, router=router,
    description="Problem ve kanıt yönetimi, ürün geliştirme (BOM, risk), deterministik finans motoru (Decimal), senaryolar.")
