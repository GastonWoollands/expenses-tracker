/**
 * API service for backend communication
 */

import { getSession } from '../firebase/auth';

const API_BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';

export interface Expense {
  id: string;
  user_id: string;
  amount: number;
  category: string;
  description: string;
  date: string;
  currency: string;
  is_fixed: boolean;
  created_at: string;
  updated_at: string;
}

export interface ExpenseCreate {
  amount: number;
  category: string;
  description: string;
  date: string;
  currency?: string;
  is_fixed?: boolean;
}

export interface ExpenseUpdate {
  amount?: number;
  category?: string;
  description?: string;
  date?: string;
  currency?: string;
  is_fixed?: boolean;
}

export interface ExpenseSummary {
  total_amount: number;
  total_count: number;
  average_amount: number;
  period: string;
  category_breakdown: Record<string, { amount: number; count: number }>;
}

export interface CategoryBreakdown {
  category: string;
  amount: number;
  count: number;
  percentage: number;
}

export interface FixedExpense {
  id: string;
  user_id: string;
  category_id?: string;
  category_name: string;
  category_key?: string;
  amount: number;
  description: string;
  day_of_month: number;
  is_active: boolean;
  currency: string;
  created_at: string;
  updated_at?: string;
}

export interface FixedExpenseCreate {
  category: string;
  amount: number;
  description: string;
  day_of_month: number;
  currency?: string;
  is_active?: boolean;
}

export interface FixedExpenseUpdate {
  category?: string;
  amount?: number;
  description?: string;
  day_of_month?: number;
  currency?: string;
  is_active?: boolean;
}

export interface Profile {
  uid: string;
  email: string;
  name: string | null;
  display_name: string | null;
  is_admin: boolean;
}

export interface WhatsAppStatus {
  connected: boolean;
  waiting_for_code: boolean;
  phone_ending: string | null;
}

export interface WhatsAppLink {
  message: string;
  url: string;
  expires_at: string;
}

export interface Person {
  email: string;
  is_admin: boolean;
  has_signed_in: boolean;
  whatsapp_connected: boolean;
}

export class ApiError extends Error {
  status: number;

  constructor(status: number, detail: unknown) {
    super(typeof detail === 'string' ? detail : `HTTP ${status}`);
    this.status = status;
  }
}

class ApiService {
  private async getAuthHeaders(): Promise<HeadersInit> {
    const token = await getSession();
    if (!token) {
      console.error('No token available - user may not be authenticated');
      throw new Error('User not authenticated');
    }

    return {
      'Authorization': `Bearer ${token}`,
      'Content-Type': 'application/json',
    };
  }

  async request<T>(
    endpoint: string,
    options: RequestInit = {}
  ): Promise<T> {
    const url = `${API_BASE_URL}${endpoint}`;
    
    const headers = await this.getAuthHeaders();

    const response = await fetch(url, {
      ...options,
      headers: {
        ...headers,
        ...options.headers,
      },
    });


    if (!response.ok) {
      const error = await response.json().catch(() => ({ detail: 'Unknown error' }));
      console.error('API: Request failed:', response.status, response.statusText, error);
      throw new ApiError(response.status, error.detail || `HTTP ${response.status}`);
    }

    const data = await response.json();
    return data;
  }

  // Authentication
  async verifyToken(): Promise<{ valid: boolean; user: any }> {
    return this.request('/auth/verify');
  }

  // Expenses
  async getExpenses(
    limit = 100, 
    offset = 0, 
    startDate?: string, 
    endDate?: string
  ): Promise<Expense[]> {
    const params = new URLSearchParams();
    params.append('limit', limit.toString());
    params.append('offset', offset.toString());
    if (startDate) params.append('start_date', startDate);
    if (endDate) params.append('end_date', endDate);
    
    const result = await this.request<Expense[]>(`/expenses?${params.toString()}`);
    return result;
  }

  async getExpense(id: string): Promise<Expense> {
    return this.request(`/expenses/${id}`);
  }

  async createExpense(expense: ExpenseCreate): Promise<Expense> {
    return this.request('/expenses', {
      method: 'POST',
      body: JSON.stringify(expense),
    });
  }

  async updateExpense(id: string, expense: ExpenseUpdate): Promise<Expense> {
    try {
      const result = await this.request<Expense>(`/expenses/${id}`, {
        method: 'PUT',
        body: JSON.stringify(expense),
      });
      return result;
    } catch (error) {
      console.error('API: updateExpense error:', error);
      throw error;
    }
  }

  async deleteExpense(id: string): Promise<{ message: string }> {
    try {
      const result = await this.request<{ message: string }>(`/expenses/${id}`, {
        method: 'DELETE',
      });
      return result;
    } catch (error) {
      console.error('API: deleteExpense error:', error);
      throw error;
    }
  }

  // Analytics
  async getExpenseSummary(month?: number, year?: number): Promise<ExpenseSummary> {
    const params = new URLSearchParams();
    if (month) params.append('month', month.toString());
    if (year) params.append('year', year.toString());
    
    return this.request(`/analytics/summary?${params.toString()}`);
  }

  // Analytics - Trends
  async getExpenseTrends(
    startDate?: string,
    endDate?: string,
    expenseType?: 'fixed' | 'variable',
    categories?: string[],
    minAmount?: number,
    maxAmount?: number
  ): Promise<Array<{ month: string; total_amount: number; count: number }>> {
    const params = new URLSearchParams();
    if (startDate) params.append('start_date', startDate);
    if (endDate) params.append('end_date', endDate);
    if (expenseType) params.append('expense_type', expenseType);
    if (categories && categories.length > 0) params.append('categories', categories.join(','));
    if (minAmount !== undefined) params.append('min_amount', minAmount.toString());
    if (maxAmount !== undefined) params.append('max_amount', maxAmount.toString());
    
    return this.request(`/analytics/trends?${params.toString()}`);
  }

  // Analytics - Patterns
  async getSpendingPatterns(
    startDate?: string,
    endDate?: string,
    expenseType?: 'fixed' | 'variable',
    categories?: string[],
    minAmount?: number,
    maxAmount?: number
  ): Promise<{
    day_of_week: Array<{
      day: string;
      day_index: number;
      total_amount: number;
      count: number;
      average: number;
    }>;
    time_of_month: Array<{
      period: string;
      total_amount: number;
      count: number;
      average: number;
    }>;
  }> {
    const params = new URLSearchParams();
    if (startDate) params.append('start_date', startDate);
    if (endDate) params.append('end_date', endDate);
    if (expenseType) params.append('expense_type', expenseType);
    if (categories && categories.length > 0) params.append('categories', categories.join(','));
    if (minAmount !== undefined) params.append('min_amount', minAmount.toString());
    if (maxAmount !== undefined) params.append('max_amount', maxAmount.toString());
    
    return this.request(`/analytics/patterns?${params.toString()}`);
  }

  // Analytics - Top Categories with Trends
  async getTopCategoriesWithTrends(
    startDate?: string,
    endDate?: string,
    expenseType?: 'fixed' | 'variable',
    categories?: string[],
    minAmount?: number,
    maxAmount?: number,
    limit: number = 10
  ): Promise<Array<{
    category: string;
    current_amount: number;
    previous_amount: number;
    count: number;
    trend_percentage: number;
    trend_direction: 'up' | 'down' | 'stable';
  }>> {
    const params = new URLSearchParams();
    if (startDate) params.append('start_date', startDate);
    if (endDate) params.append('end_date', endDate);
    if (expenseType) params.append('expense_type', expenseType);
    if (categories && categories.length > 0) params.append('categories', categories.join(','));
    if (minAmount !== undefined) params.append('min_amount', minAmount.toString());
    if (maxAmount !== undefined) params.append('max_amount', maxAmount.toString());
    params.append('limit', limit.toString());
    
    return this.request(`/analytics/top-categories?${params.toString()}`);
  }

  // Analytics - Category Breakdown (updated to accept filters)
  async getCategoryBreakdown(
    startDate?: string,
    endDate?: string,
    expenseType?: 'fixed' | 'variable',
    categories?: string[],
    minAmount?: number,
    maxAmount?: number
  ): Promise<CategoryBreakdown[]> {
    const params = new URLSearchParams();
    if (startDate) params.append('start_date', startDate);
    if (endDate) params.append('end_date', endDate);
    if (expenseType) params.append('expense_type', expenseType);
    if (categories && categories.length > 0) params.append('categories', categories.join(','));
    if (minAmount !== undefined) params.append('min_amount', minAmount.toString());
    if (maxAmount !== undefined) params.append('max_amount', maxAmount.toString());
    
    return this.request(`/analytics/categories?${params.toString()}`);
  }

  // Analytics - Fixed vs Variable Comparison
  async getFixedVsVariableComparison(
    startDate?: string,
    endDate?: string,
    categories?: string[],
    minAmount?: number,
    maxAmount?: number
  ): Promise<{
    fixed: { amount: number; count: number; percentage: number };
    variable: { amount: number; count: number; percentage: number };
  }> {
    const params = new URLSearchParams();
    if (startDate) params.append('start_date', startDate);
    if (endDate) params.append('end_date', endDate);
    if (categories && categories.length > 0) params.append('categories', categories.join(','));
    if (minAmount !== undefined) params.append('min_amount', minAmount.toString());
    if (maxAmount !== undefined) params.append('max_amount', maxAmount.toString());
    
    return this.request(`/analytics/fixed-vs-variable?${params.toString()}`);
  }

  // Fixed Expenses
  async getFixedExpenses(): Promise<FixedExpense[]> {
    return this.request('/api/v1/fixed-expenses');
  }

  async getFixedExpense(id: string): Promise<FixedExpense> {
    return this.request(`/api/v1/fixed-expenses/${id}`);
  }

  async createFixedExpense(fixedExpense: FixedExpenseCreate): Promise<FixedExpense> {
    return this.request('/api/v1/fixed-expenses', {
      method: 'POST',
      body: JSON.stringify(fixedExpense),
    });
  }

  async updateFixedExpense(id: string, fixedExpense: FixedExpenseUpdate): Promise<FixedExpense> {
    return this.request(`/api/v1/fixed-expenses/${id}`, {
      method: 'PUT',
      body: JSON.stringify(fixedExpense),
    });
  }

  async deleteFixedExpense(id: string): Promise<{ message: string }> {
    return this.request(`/api/v1/fixed-expenses/${id}`, {
      method: 'DELETE',
    });
  }

  async applyFixedExpensesForMonth(year: number, month: number): Promise<{ message: string; count: number; year: number; month: number }> {
    return this.request(`/api/v1/fixed-expenses/apply/${year}/${month}`, {
      method: 'POST',
    });
  }

  // User Budget Categories
  async getUserBudgetCategories(): Promise<{
    categories: Array<{
      key: string;
      name: string;
      description: string;
      is_user_selected: boolean;
    }>;
    is_fallback: boolean;
  }> {
    return this.request('/api/v1/budgets/categories');
  }

  // All Categories (Global)
  async getAllCategories(): Promise<{
    categories: Array<{
      key: string;
      name: string;
      description: string;
      is_user_selected: boolean;
    }>;
  }> {
    return this.request('/api/v1/budgets/all-categories');
  }

  // Account
  async getProfile(): Promise<Profile> {
    return this.request('/api/v1/users/me');
  }

  async getWhatsAppStatus(): Promise<WhatsAppStatus> {
    return this.request('/api/v1/whatsapp');
  }

  async linkWhatsApp(): Promise<WhatsAppLink> {
    return this.request('/api/v1/whatsapp/link', { method: 'POST' });
  }

  async getPeople(): Promise<Person[]> {
    return this.request('/api/v1/people');
  }

  async invitePerson(email: string): Promise<{ invited: boolean }> {
    return this.request('/api/v1/people', { method: 'POST', body: JSON.stringify({ email }) });
  }

  async removePerson(email: string): Promise<{ removed: boolean }> {
    return this.request(`/api/v1/people/${encodeURIComponent(email)}`, { method: 'DELETE' });
  }

  // Chatbot
  async queryChatbot(
    question: string,
    history?: Array<{ user: string; bot: string }>
  ): Promise<{
    answer: string;
    intent: string;
    should_log_expense: boolean;
    data?: Array<Record<string, any>>;
    error?: string;
  }> {
    return this.request('/api/v1/chatbot/query', {
      method: 'POST',
      body: JSON.stringify({ question, history }),
    });
  }
}

export const apiService = new ApiService();
