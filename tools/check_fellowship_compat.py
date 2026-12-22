"""Verify the published Fellowship package with the installed Python core."""

from openverb_fellowship import Fellowship, FellowshipExecutor, ai_safe_policy


def main():
    fellowship = Fellowship("compatibility")

    @fellowship.verb(name="record.read", description="Read a record.",
                     params={"id": {"type": "string", "required": True}},
                     returns={"id": {"type": "string"}})
    def read(params):
        return {"verb": "record.read", "status": "success", "data": params}

    @fellowship.verb(name="record.write", description="Write a record.",
                     params={"id": {"type": "string", "required": True}}, requires_confirmation=True)
    def write(_params):
        raise AssertionError("Unapproved write must not execute.")

    executor = FellowshipExecutor(fellowship, policy=ai_safe_policy())
    assert executor.execute({"verb": "record.read", "params": {"id": "one"}})["status"] == "success"
    assert executor.execute({"verb": "record.read", "params": {"id": 1}})["status"] == "error"
    assert executor.execute({"verb": "record.read", "params": {"id": "one", "extra": 1}})["status"] == "error"
    assert executor.execute({"verb": "record.write", "params": {"id": "one"}})["skipped"]
    print("Published Fellowship compatibility passed.")


if __name__ == "__main__":
    main()
