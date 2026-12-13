import type { Run } from "./model";

export default function Inspection({ run }: { run: Run }) {
  return <div className="page"><p>{run.name}</p></div>;
}
