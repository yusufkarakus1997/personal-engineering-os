from ...core.registry import ModuleSpec
from .router import router
from .spec import ENTITIES, MIGRATIONS

MODULE = ModuleSpec(
    name="hardware", title="Donanım envanteri", version="1.7.0", migrations=MIGRATIONS, entities=ENTITIES, router=router,
    description="Malzeme envanteri, veri sayfaları (aranabilir), robot mühendislik hesaplayıcıları. Donanıma komut göndermez.")
