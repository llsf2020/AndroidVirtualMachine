# Keep the upstream container base unchanged for comparison builds.
$(call inherit-product, device/redroid/redroid_arm64_only.mk)
$(call inherit-product, device/avm/arm64/avm.mk)

PRODUCT_NAME := avm_arm64
PRODUCT_DEVICE := avm_arm64
PRODUCT_BRAND := AVM
PRODUCT_MANUFACTURER := AVM
PRODUCT_MODEL := AVM Phone
