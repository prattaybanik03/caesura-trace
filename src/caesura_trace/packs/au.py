"""The Australian pack: the kinds it declares. Its rules live in the core for now."""

from caesura_trace.core.packs import Pack

AU = Pack(
    name="AU",
    version=2,
    date_orders=("DMY", "YMD"),
    kinds=(
        "AU_TFN",
        "AU_ABN",
        "AU_ACN",
        "AU_MEDICARE",  # 10 digits, or 11 with the individual reference number
        "AU_IHI",
        "AU_DVA",
        "AU_BSB",
        "AU_NDIS",
        "AU_PHONE",  # mobile and landline
        "AU_PASSPORT",  # found only beside a label
        "AU_DRIVER_LICENCE",  # a licence or licence card number, beside a label
    ),
)
