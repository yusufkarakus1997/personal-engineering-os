from ...core.registry import ModuleSpec
from .router import router
from .spec import ENTITIES, MIGRATIONS

MODULE = ModuleSpec(
    name="career", title="Kariyer ve portföy", version="1.9.0", migrations=MIGRATIONS, entities=ENTITIES, router=router,
    description="Kanıta dayalı yetkinlik tahmini, portföy (kullanıcı ve AI katkısı ayrı), ATS uyumlu CV, ilan karşılaştırma ve öğrenme planı.")
