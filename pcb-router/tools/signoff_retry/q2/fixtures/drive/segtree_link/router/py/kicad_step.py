"""kicad_step.py of the stub code tree for q2seg.py's reference (the coordinator 11-18 13:3x, item 2): the link routers'
context(where, log=None, entries=None) (link 1 e5230fa, link 2 9739c14 router/py/kicad_step.py), KicadStepError, and
(chk_q2fix 乙2) STOP_RC and KicadRunStop, a BaseException (1b94070 kicad_step.py:190, :194). Records nothing. Not the
router's code."""

STOP_RC = 79                        # a board process stopped for its environment (KicadRunStop): no row


class KicadStepError(RuntimeError):
    pass


class KicadRunStop(BaseException):
    def __init__(self, stop, text=None, step=None, where=None):
        BaseException.__init__(self, stop, text)
        self.stop, self.text, self.step, self.where = stop, text, step, where


class context:
    def __init__(self, where, log=None, entries=None):
        self.where = where
        self.log = log
        self.entries = entries
        self.steps = []

    def __enter__(self):
        return self.steps

    def __exit__(self, *exc):
        return False
