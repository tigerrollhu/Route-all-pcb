"""ingest.py of the stub code tree for q2seg.py's reference (chk_q2fix 乙3): only the link routers' REF_ENV_KEYS
(1b94070 / 2e25599 router/py/ingest.py, JM 1.3 / 1.6: the keys the pin job's step environment unsets), which q2seg.py
reads from this file's source as pins/pin_tool.py ref_env_keys_from does. Not the router's code; never run."""

REF_ENV_KEYS = ("PCBR_A16", "PCBR_S0_FILL1", "PCBR_KICAD_THREADS", "PCBR_HUMAN_REF", "PCBR_ROLE_HUMAN", "PCBR_NECKS",
                "PCBR_VIP", "PCBR_GUIDE_NECK", "PCBR_PAIR_CLASSGAP", "PCBR_ROLES", "PCBR_ORACLE_CHECK", "PCBR_EXE",
                "KBOARD_REFILL_TIMEOUT", "PCBR_RGRID", "PCBR_RGRID_N", "PCBR_FT_ORDER", "PCBR_FT_DEBUG",
                "PCBR_DP_DEBUG")
