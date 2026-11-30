import { Navigate, Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import CVGen from "./pages/CVGen";
import MOLSigner from "./pages/MOLSigner";

const App = () => {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Navigate to="/cv-gen" replace />} />
        <Route path="/cv-gen" element={<CVGen />} />
        <Route path="/offerletter" element={<MOLSigner />} />
        <Route path="*" element={<Navigate to="/cv-gen" replace />} />
      </Route>
    </Routes>
  );
};

export default App;
