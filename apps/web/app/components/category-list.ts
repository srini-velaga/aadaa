"use client";

import { createContext, use } from "react";
import { categories } from "../(shell)/transactions/filters";
import type { TransactionCategoryOption } from "./transactions/transactions.types";

/** Every category there is on this page. Only the built-in ones without a provider. */
export const CategoryList =
  createContext<readonly TransactionCategoryOption[]>(categories);

export const useCategories = () => use(CategoryList);
