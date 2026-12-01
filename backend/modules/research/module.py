from ...core.registry import ModuleSpec
from .router import router
from .spec import ENTITIES, MIGRATIONS

MODULE = ModuleSpec(
    name="research", title="Akademik araştırma", version="1.5.0", migrations=MIGRATIONS, entities=ENTITIES, router=router,
    description="Makale PDF'leri (sayfa referanslı), kaynaklı soru-cevap, araştırma projeleri, boşluk kanıt kuralları, BibTeX, şablonlar.")
