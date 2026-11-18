export const chloeVideoSearchField = {
  label: '筛选作品编号',
  placeholder: '输入编号，如 V005',
};

export function matchesChloeVideoId(id: string, input: string) {
  return id.toUpperCase().includes(input.trim().toUpperCase());
}
