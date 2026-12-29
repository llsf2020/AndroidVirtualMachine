# Native x86_64 container for simulator testing; share the AVM HAL modules.
$(call inherit-product, device/redroid/redroid_x86_64_only.mk)
$(call inherit-product, device/avm/arm64/avm.mk)

PRODUCT_NAME := avm_x86_64
PRODUCT_DEVICE := avm_x86_64
PRODUCT_BRAND := AVM
PRODUCT_MANUFACTURER := AVM
PRODUCT_MODEL := AVM Phone x86_64
