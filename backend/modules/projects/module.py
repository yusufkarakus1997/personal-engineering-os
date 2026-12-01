from ...core.registry import ModuleSpec
from .router import router
from .spec import ENTITIES, MIGRATIONS

MODULE = ModuleSpec(
    name="projects", title="Proje merkezi", version="1.7.0", migrations=MIGRATIONS, entities=ENTITIES, router=router,
    description="Gereksinim, mimari, BOM, kilometre taşı, test, risk, FMEA, karar, teknik borç, haftalık ilerleme, sürüm.")
