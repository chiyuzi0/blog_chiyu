export interface FriendLink {
  name: string;
  url: string;
  description: string;
}

/** 友情链接列表：新增友链直接往这里加一条即可 */
export const FRIENDS: FriendLink[] = [
  {
    name: "Sylvia.blog",
    url: "https://anoxico.github.io/sylvia-blog-site/",
    description: "不是所有的事都会有答案",
  },
];
