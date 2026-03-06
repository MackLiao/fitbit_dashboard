import { useQuery } from "@tanstack/react-query";
import api from "@/api/client";
import type { IntradayResponse, DailySummaryResponse, SleepResponse } from "@/types";

export function useIntradayData(collection: string, userId: string, date: string) {
  return useQuery<IntradayResponse>({
    queryKey: ["intraday", collection, userId, date],
    queryFn: async () => {
      const { data } = await api.get(`/intraday/${collection}/${userId}/${date}`);
      return data;
    },
    enabled: !!userId && !!date,
  });
}

export function useDailySummary(userId: string, date: string) {
  return useQuery<DailySummaryResponse>({
    queryKey: ["summary", userId, date],
    queryFn: async () => {
      const { data } = await api.get(`/summary/${userId}/${date}`);
      return data;
    },
    enabled: !!userId && !!date,
  });
}

export function useSleepData(userId: string, date: string) {
  return useQuery<SleepResponse>({
    queryKey: ["sleep", userId, date],
    queryFn: async () => {
      const { data } = await api.get(`/sleep/${userId}/${date}`);
      return data;
    },
    enabled: !!userId && !!date,
  });
}

export function useIntradayRange(
  collection: string,
  userId: string,
  startDate: string,
  endDate: string,
) {
  return useQuery<IntradayResponse[]>({
    queryKey: ["intraday-range", collection, userId, startDate, endDate],
    queryFn: async () => {
      const { data } = await api.get(
        `/intraday/${collection}/${userId}?start_date=${startDate}&end_date=${endDate}`,
      );
      return data;
    },
    enabled: !!userId && !!startDate && !!endDate,
  });
}
