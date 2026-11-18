import { Navigate, Route, Routes } from "react-router"
import DataPage from "@/pages/Data"
import GeneratePage from "@/pages/Generate"
import Layout from "@/pages/Layout"
import ResultsPage from "@/pages/Results"

export function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<GeneratePage />} />
        <Route path="results/:jobId" element={<ResultsPage />} />
        <Route path="data" element={<DataPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}

export default App
