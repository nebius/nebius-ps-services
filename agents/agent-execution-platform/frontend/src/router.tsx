import { createBrowserRouter } from "react-router";
import { FoundationPage } from "./FoundationPage";

export const routes = [{ path: "/", element: <FoundationPage /> }];
export const router = createBrowserRouter(routes);
