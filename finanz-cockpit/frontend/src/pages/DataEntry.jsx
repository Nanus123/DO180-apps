import { useState } from "react";
import { Page, Tabs } from "../components/ui.jsx";
import RecordManager from "../components/RecordManager.jsx";
import { SCHEMAS } from "../schemas.js";

export default function DataEntry() {
  const [tab, setTab] = useState("income");
  const tables = ["income", "deductions", "assets", "holdings", "insurances"];
  return (
    <Page title="My data" subtitle="Manual entry and corrections">
      <Tabs tabs={tables.map((t) => [t, SCHEMAS[t].title])} value={tab} onChange={setTab} />
      <RecordManager key={tab} table={tab} {...SCHEMAS[tab]} />
    </Page>
  );
}
