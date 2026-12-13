import type { Run } from "./model";

export default function Review({ run }: { run: Run }) {
  return <div className="page"><p>{run.name}</p></div>;
}
