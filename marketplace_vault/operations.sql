CREATE TABLE operational_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    maintenance INTEGER NOT NULL DEFAULT 0 CHECK (maintenance IN (0, 1)),
    recovery_locked INTEGER NOT NULL DEFAULT 0 CHECK (recovery_locked IN (0, 1))
) STRICT;
INSERT INTO operational_state (id) VALUES (1);

CREATE TRIGGER operational_recovery_lock
BEFORE UPDATE OF recovery_locked ON operational_state
WHEN OLD.recovery_locked = 1 AND NEW.recovery_locked = 0
BEGIN
    SELECT RAISE(ABORT, 'Recovery lock requires a reviewed reconciliation procedure');
END;
