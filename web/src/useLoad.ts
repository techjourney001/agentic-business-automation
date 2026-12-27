import { useCallback, useEffect, useState } from "react";
import type { Call } from "./api";

/** Loads one path of the API. `reload` asks again. */
export function useLoad<T>(call: Call, path: string) {
  const [data, setData] = useState<T | null>(null);
  const [problem, setProblem] = useState("");
  const reload = useCallback(
    () =>
      call<T>(path).then(
        (found) => {
          setData(found);
          setProblem("");
        },
        (error: Error) => setProblem(error.message),
      ),
    [call, path],
  );
  useEffect(() => {
    void reload();
  }, [reload]);
  return { data, problem, reload };
}
