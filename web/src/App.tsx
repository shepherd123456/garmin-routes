import { Navigate, Route, Routes } from "react-router"
import DataPage from "@/pages/Data"
import GeneratePage from "@/pages/Generate"
import GuidePage from "@/pages/Guide"
import Layout from "@/pages/Layout"
import LearnedPage from "@/pages/Learned"
import ResultsPage from "@/pages/Results"
import RoutesPage from "@/pages/Routes"
import RunPage from "@/pages/Runs"
import UploadPage from "@/pages/Upload"

export function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<GeneratePage />} />
        <Route path="results/:jobId" element={<ResultsPage />} />
        <Route path="routes" element={<RoutesPage />} />
        <Route path="upload" element={<UploadPage />} />
        <Route path="runs/:runId" element={<RunPage />} />
        <Route path="learned" element={<LearnedPage />} />
        <Route path="data" element={<DataPage />} />
        <Route path="guide" element={<GuidePage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}

export default App
