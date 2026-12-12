"""Configuration subsystem."""

# Names accepted by CLI argument parsing, without opening any importer.
LEGACY = 'legacy'
POSTING = 'document-recorder-scalar-v1'
POSTING_FORMS = 'document-recorder-forms-v1'
ACCUMULATION = 'accumulation-balance-scalar-v1'
INVENTORY = 'accumulation-reference-v1'
INVENTORY_ENUM = 'inventory-enum-v1'
INVENTORY_ENUM_FORMS = 'inventory-enum-forms-v1'
MAIN_DEMO = 'main-demo-v1'
PROFILES = (LEGACY, POSTING, POSTING_FORMS, ACCUMULATION, INVENTORY, INVENTORY_ENUM, INVENTORY_ENUM_FORMS, MAIN_DEMO)
